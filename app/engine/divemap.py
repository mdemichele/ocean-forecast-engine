"""Good / fair / no-go for Maui dive and snorkel sites, hour by hour in daylight.

The worst single factor decides, the way a careful diver would call it: calm wind does not
make up for surf. Missing data can only lower a rating, never raise it.

* Waves: each swell is put through the same site exposure and breaking formula as the surf
  spots, and the bigger sets are rated. Longer periods count for more, as they do for surge.
* Wind: speed at the site, for chop and drift.
* Rain: the last 72 hours on the slopes that drain to the site. Hawaii's Department of Health
  says to stay out of brown water for 48 to 72 hours after heavy rain.
* State water advisories: an open one covering the site makes today no-go. Nobody knows when it will lift,
  so later days are held at fair or worse.
* Tide: only matters at shallow sites, where low water leaves less room over the reef.

Swell windows follow each site's line of sight to open ocean past the neighboring land. Molokini's
crater faces north, but Maui blocks north swell there, so its afternoon chop shows up as wind.

The limits below are starting guesses, not published standards. Tune them against real dives.
Visibility is inferred from the same inputs. Nothing here measures it.

Each site also carries long-term water sampling from the nearest beach (``reef_water.json``, built by
``scripts/build_reef_water.py``). It is months old by design, so it never touches a rating.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ..sources import coops, doh, nws, openmeteo
from . import surf, tide
from .forecast import _iso, _r, _safe
from .swellmap import PARTITIONS, _column

_DATA = json.loads((Path(__file__).parent.parent / "dive_sites.json").read_text())
SITES, RAIN_AREAS = _DATA["sites"], _DATA["rain_areas"]
WATER = json.loads((Path(__file__).parent.parent / "reef_water.json").read_text(encoding="utf-8"))

TZ = ZoneInfo("Pacific/Honolulu")
DAYS = 7
FIRST_HOUR, LAST_HOUR = 7, 17
RAIN_HOURS = 72

SURF_FT = (3.0, 5.0)       # at or under the first is good, over the second is no-go
SURF_FT_LOW_TIDE = (2.0, 4.0)  # shallow sites at low tide
WIND_KN = (10, 17)
RAIN_IN = (0.25, 1.0)

ADVISORY_KM = 1.0          # the state maps a strip of shoreline, and sites sit a little offshore

ORDER = ("good", "fair", "no_go")


def _level(value: float, limits: tuple[float, float]) -> int:
    return 0 if value <= limits[0] else 1 if value <= limits[1] else 2


def rate(surf_ft: float, wind_kn: float | None, rain_in: float | None, low_and_shallow: bool = False) -> dict:
    """Rating, the reasons for it (worst first) and a visibility guess."""
    found = []
    w = _level(surf_ft, SURF_FT_LOW_TIDE if low_and_shallow else SURF_FT)
    if w:
        text = f"sets around {surf_ft:.0f} ft"
        found.append((w, ("Heavy surf and surge, " if w == 2 else "Some surge, ") + text + (" over a shallow reef at low tide" if low_and_shallow else "")))
    if wind_kn is None:
        found.append((1, "No wind forecast"))
    elif v := _level(wind_kn, WIND_KN):
        found.append((v, f"{'Strong wind' if v == 2 else 'Choppy'}, {wind_kn:.0f} knots"))
    if rain_in is None:
        found.append((1, "No rain data, so check the water color"))
    elif r := _level(rain_in, RAIN_IN):
        found.append((r, f"{rain_in:.1f} in of rain in 3 days, {'brown water likely' if r == 2 else 'may be murky near streams'}"))
    found.sort(key=lambda f: -f[0])

    if rain_in is None or wind_kn is None:
        vis = None
    else:
        k = max(_level(surf_ft, SURF_FT), _level(rain_in, RAIN_IN), 1 if wind_kn > 15 else 0)
        vis = ("clear", "mixed", "murky")[k]
    return {"rating": ORDER[found[0][0] if found else 0], "reasons": [t for _, t in found], "visibility": vis}


def site_advisories(site: dict, advisories: list[dict] | None) -> list[dict]:
    """Advisories for one site. ``rated`` is False where it is shown but doesn't count."""
    out = []
    for a in advisories or []:
        if a["scope"] == "area" and doh.distance_km(a["shape"], site["lat"], site["lon"]) > ADVISORY_KM:
            continue
        # Molokini has no streams, so an island-wide advisory about runoff is only a note there.
        rated = a["scope"] == "area" or bool(site.get("rain_area"))
        out.append({**{k: a[k] for k in ("id", "type", "title", "posted", "url", "scope")}, "rated": rated})
    return out


def apply_advisories(hour: dict, advisories: list[dict], today: str) -> dict:
    """Lower an hour's rating for the advisories that count. Never raises one."""
    counted = [a for a in advisories if a["rated"]]
    if not counted:
        return hour
    placed = [a for a in counted if a["scope"] != "unknown"]
    if placed and hour["date"] == today:
        level, reason = 2, f"State water advisory: {placed[0]['type']}"
    elif placed:
        level, reason = 1, f"State water advisory open now ({placed[0]['type']}), so check before you go"
    else:
        level, reason = 1, "A state water advisory on Maui may cover this site"
    old = ORDER.index(hour["rating"])
    reasons = [reason, *hour["reasons"]] if level >= old else [*hour["reasons"], reason]
    vis = hour.get("visibility")
    if any("Brown Water" in a["type"] for a in counted):
        vis = "murky" if level == 2 else None  # rain and waves alone could still say "clear"
    return {**hour, "rating": ORDER[max(level, old)], "reasons": reasons, "visibility": vis}


def best_window(hours: list[dict]) -> dict | None:
    """The longest run at the day's best rating; the earliest one on a tie. None if all no-go."""
    top = min((ORDER.index(h["rating"]) for h in hours), default=2)
    if top == 2:
        return None
    best, run = [], []
    for h in hours:
        joined = run and datetime.fromisoformat(h["time"]) - datetime.fromisoformat(run[-1]["time"]) == timedelta(hours=1)
        run = (run + [h] if joined else [h]) if ORDER.index(h["rating"]) == top else []
        if len(run) > len(best):
            best = run
    return {"rating": ORDER[top], "start": best[0]["time"],
            "end": _iso(datetime.fromisoformat(best[-1]["time"]) + timedelta(hours=1))}


def outlook(sites: list[dict]) -> dict | None:
    """The next day worth diving: the first with a good window anywhere, or failing that the first with a fair one.

    The longest window that day wins, and the site list order breaks ties. None if every site is no-go all week."""
    dates = sorted({d for s in sites for d in s["best"]})
    for rating in ORDER[:2]:
        for date in dates:
            found = [(s, s["best"][date]) for s in sites if (s["best"].get(date) or {}).get("rating") == rating]
            if found:
                site, w = max(found, key=lambda f: datetime.fromisoformat(f[1]["end"]) - datetime.fromisoformat(f[1]["start"]))
                return {"date": date, "first_day": date == dates[0], "site": site["id"], **w, "sites": [s["id"] for s, _ in found]}
    return None


def _rain_totals(loc: dict) -> dict[datetime, float]:
    """Inches over the RAIN_HOURS up to each hour, skipping hours without a full record."""
    times, mm = openmeteo.parse_times(loc["hourly"]["time"]), loc["hourly"].get("precipitation") or []
    out = {}
    for i in range(RAIN_HOURS - 1, len(mm)):
        window = mm[i - RAIN_HOURS + 1:i + 1]
        if None not in window:
            out[times[i]] = sum(window) / 25.4
    return out


def build(marine: list[dict], weather: list[dict] | None, tides: dict[str, list[dict]],
          alerts: list[dict] | None, now: datetime, advisories: list[dict] | None = None) -> dict:
    """``weather`` covers the sites in order, then the rain areas. ``alerts`` or ``advisories`` None means unchecked."""
    today = now.astimezone(TZ).date().isoformat()
    start = now.replace(minute=0, second=0, microsecond=0)
    rain = {}
    if weather:
        rain = {k: _rain_totals(loc) for k, loc in zip(RAIN_AREAS, weather[len(SITES):])}
    sites = []
    for n, (site, sea) in enumerate(zip(SITES, marine)):
        times = openmeteo.parse_times(sea["hourly"]["time"])
        air = {}
        if weather:
            h = weather[n]["hourly"]
            air = {t: (s, d) for t, s, d in zip(openmeteo.parse_times(h["time"]), h["wind_speed_10m"], h["wind_direction_10m"])}
        tide_at = tide.curve(tides.get(site["tide_station"]) or [], times)
        hours = []
        for i, t in enumerate(times):
            local = t.astimezone(TZ)
            if t < start or not FIRST_HOUR <= local.hour <= LAST_HOUR:
                continue
            parts = []
            for kind, var in PARTITIONS.items():
                hs, tp, d = (_column(sea["hourly"], f"{var}_{f}", len(times))[i] for f in ("height", "period", "direction"))
                if None not in (hs, tp, d) and tp > 0:
                    parts.append({"type": kind, "hs": hs, "tp": tp, "dir": d})
            if not parts:  # no wave data is not the same as a calm sea
                continue
            s = surf.surf_at_spot(parts, site)
            wind_kn, wind_dir = air.get(t, (None, None))
            td = tide_at.get(t)
            # Molokini is an islet with no streams.
            rain_in = rain.get(site["rain_area"], {}).get(t) if site.get("rain_area") else 0.0
            low = bool(site.get("shallow") and td and td["category"] == "low")
            main = max(s["partitions"], key=lambda p: p["hb_m"])
            hours.append({
                "time": _iso(t), "date": local.date().isoformat(),
                **rate(s["face_ft_max"], wind_kn, rain_in, low),
                "surf_ft": _r(s["face_ft_max"], 1),
                "swell": {"hs_m": _r(main["hs"]), "tp_s": _r(main["tp"], 1), "dir": _r(main["dir"], 0)},
                "wind_kn": _r(wind_kn, 0), "wind_dir": _r(wind_dir, 0),
                "rain_in": _r(rain_in) if site.get("rain_area") else None,
                "tide_ft": _r(td["ft"], 1) if td else None, "tide_trend": td["trend"] if td else None,
            })
        warned = site_advisories(site, advisories)
        hours = [apply_advisories(h, warned, today) for h in hours]
        days: dict[str, list[dict]] = {}
        for h in hours:
            days.setdefault(h["date"], []).append(h)
        sites.append({**{k: site[k] for k in ("id", "name", "region", "lat", "lon", "access")},
                      "hours": hours, "best": {d: best_window(hs) for d, hs in days.items()},
                      "advisories": warned, "water": WATER["sites"].get(site["id"])})
    return {"generated_at": _iso(now), "tz": str(TZ), "alerts": alerts, "sites": sites,
            "advisories": None if advisories is None else [{k: v for k, v in a.items() if k != "shape"} for a in advisories],
            "water_info": {k: v for k, v in WATER.items() if k != "sites"}, "outlook": outlook(sites)}


async def snapshot(site_id: str, when: datetime) -> dict | None:
    """What the app says about one site at a time in the last day, for the dive log. None if it can't tell.

    It uses the newest model run, so it can differ a little from what the page showed that morning."""
    if not timedelta(minutes=-10) <= datetime.now(timezone.utc) - when <= timedelta(hours=24):
        return None
    out = await _load(when, days=1, past_days=1)
    hours = next(s["hours"] for s in out["sites"] if s["id"] == site_id)
    if not hours or abs(datetime.fromisoformat(hours[0]["time"]) - when) > timedelta(hours=1):
        return None
    keep = ("time", "rating", "reasons", "visibility", "surf_ft", "wind_kn", "rain_in", "tide_ft")
    return {k: hours[0][k] for k in keep}


async def maui() -> dict:
    out = await _load(datetime.now(timezone.utc), DAYS)
    if not any(s["hours"] for s in out["sites"]):
        raise RuntimeError("wave model returned no data for the dive sites")
    return out


async def _load(now: datetime, days: int, past_days: int = 0) -> dict:
    stations = sorted({s["tide_station"] for s in SITES})
    marine, weather, alerts, advisories, *preds = await asyncio.gather(
        openmeteo.marine_points([(s["model_lat"], s["model_lon"]) for s in SITES], days, past_days),
        _safe(openmeteo.weather_points([(s["lat"], s["lon"]) for s in SITES] + [tuple(p) for p in RAIN_AREAS.values()],
                                       RAIN_HOURS // 24 + past_days, days), "dive map weather"),
        _safe(nws.maui_alerts(), "NWS alerts"),
        _safe(doh.maui_advisories(), "state water advisories"),
        *(_safe(coops.predictions(s, now, days + 1), f"tides {s}") for s in stations),
    )
    return build(marine, weather, {s: p["hilo"] for s, p in zip(stations, preds) if p}, alerts, now, advisories)
