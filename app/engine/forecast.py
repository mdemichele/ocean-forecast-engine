"""Forecast orchestrator: fetch every source concurrently and assemble a spot forecast."""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np

from ..sources import coops, ndbc, openmeteo
from . import ensemble, rating, spectral, surf, tide, wind

log = logging.getLogger(__name__)

HINDCAST_DAYS = 3
FORECAST_DAYS = 16


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def _r(x, nd=2):
    if x is None:
        return None
    try:
        if math.isnan(x):
            return None
    except TypeError:
        return x
    return round(float(x), nd)


async def _safe(coro, what: str):
    try:
        return await coro
    except Exception as exc:  # upstreams fail independently; degrade gracefully
        log.warning("%s unavailable: %r", what, exc)
        return None


async def buoy_report(buoy_id: str) -> dict | None:
    obs, spec = await asyncio.gather(
        _safe(ndbc.stdmet(buoy_id), f"buoy {buoy_id} stdmet"),
        _safe(ndbc.directional_spectrum(buoy_id), f"buoy {buoy_id} spectrum"),
    )
    if not obs:
        return None
    latest = next((o for o in obs if o["hs"] is not None), None)
    analysis = None
    if spec:
        try:
            analysis = await asyncio.to_thread(spectral.analyze_record, spec[0])
        except Exception as exc:
            log.warning("spectral analysis failed for %s: %s", buoy_id, exc)
    cutoff = datetime.now(timezone.utc) - timedelta(days=HINDCAST_DAYS)
    return {
        "id": buoy_id,
        "obs": obs,
        "latest": latest,
        "analysis": analysis,
        "history": [o for o in obs if o["time"] >= cutoff and o["hs"] is not None],
    }


def _weighted_period(times, models, weights) -> np.ndarray:
    num = np.zeros(len(times))
    den = np.zeros(len(times))
    for m, cols in models.items():
        if "wave_period" not in cols:
            continue
        v = np.array([np.nan if x is None else x for x in cols["wave_period"]], dtype=float)
        ok = ~np.isnan(v)
        num[ok] += weights.get(m, 0) * v[ok]
        den[ok] += weights.get(m, 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, num / den, np.nan)


async def spot_forecast(spot: dict, include_raw: bool = False) -> dict:
    """Assemble a spot forecast. ``include_raw`` adds each wave model's uncorrected Hs,
    which the archive keeps so model bias can be learned later."""
    now = datetime.now(timezone.utc)
    now_h = now.replace(minute=0, second=0, microsecond=0)

    marine, extras, wnd, tides, buoy = await asyncio.gather(
        openmeteo.marine_ensemble(spot["model_lat"], spot["model_lon"], HINDCAST_DAYS, FORECAST_DAYS),
        _safe(openmeteo.marine_extras(spot["model_lat"], spot["model_lon"], FORECAST_DAYS), "marine extras"),
        _safe(openmeteo.wind_ensemble(spot["lat"], spot["lon"], 1, FORECAST_DAYS), "wind"),
        _safe(coops.predictions(spot["tide_station"], now, FORECAST_DAYS + 1), "tides") if spot.get("tide_station") else asyncio.sleep(0),
        buoy_report(spot["buoy"]) if spot.get("buoy") else asyncio.sleep(0),
    )

    times = marine["times"]
    obs_hourly = ndbc.hourly_hs(buoy["obs"]) if buoy else {}
    ens = ensemble.build(times, marine["models"], obs_hourly, now)
    parts_by_hour, part_src = ensemble.partitions(times, marine["models"], ens["weights"], ens["hs"])
    period = _weighted_period(times, marine["models"], ens["weights"])

    wind_by_t = wind.build(times, wnd) if wnd else {}
    tide_by_t = tide.curve(tides["hilo"], times) if tides else {}
    sst_by_t = {}
    if extras and extras.get("sst"):
        sst_by_t = {t: v for t, v in zip(extras["times"], extras["sst"]) if v is not None}

    hours = []
    for i, t in enumerate(times):
        if t < now_h or np.isnan(ens["hs"][i]):
            continue
        s = surf.surf_at_spot(parts_by_hour[i], spot)
        w = wind_by_t.get(t)
        wc = surf_wind = None
        if w:
            wc = wind.classify(w["speed_kn"], w["dir"], spot["offshore_wind"])
            surf_wind = {**{k: _r(v, 1) for k, v in w.items()}, **wc}
        td = tide_by_t.get(t)
        mid = (s["face_ft_min"] + s["face_ft_max"]) / 2
        prim = s["primary"]
        rt = rating.rate(mid, spot["ideal_face_ft"], wc["score"] if wc else 0.8,
                         prim["tp"] if prim else None, td["level"] if td else None, spot["tide_pref"])
        if s["face_ft_max"] < 1.0:
            rt["label"], rt["score"] = "Flat", 0.0
        te = period[i] if not np.isnan(period[i]) else (prim["tp"] * 0.85 if prim else None)
        hours.append({
            "time": _iso(t),
            "hs_m": _r(ens["hs"][i]),
            "hs_lo_m": _r(max(ens["hs"][i] - ens["sigma"][i], 0)),
            "hs_hi_m": _r(ens["hs"][i] + ens["sigma"][i]),
            "n_models": int(ens["n_members"][i]),
            "partition_model": part_src[i],
            "power_kw_m": _r(spectral.wave_power_kw_per_m(ens["hs"][i], te), 1) if te else None,
            "surf": {
                "face_ft_min": _r(s["face_ft_min"], 1),
                "face_ft_max": _r(s["face_ft_max"], 1),
                "hawaiian_ft_min": _r(s["hawaiian_ft_min"], 1),
                "hawaiian_ft_max": _r(s["hawaiian_ft_max"], 1),
            },
            "swells": [
                {"type": p["type"], "hs_m": _r(p["hs"]), "tp_s": _r(p["tp"], 1), "dir": _r(p["dir"], 0),
                 "exposure": _r(p["exposure"]), "face_ft": _r(p["face_ft"], 1)}
                for p in s["partitions"]
            ],
            "wind": surf_wind,
            "tide": {"ft": _r(td["ft"]), "trend": td["trend"], "category": td["category"]} if td else None,
            "sst_c": _r(sst_by_t.get(t), 1),
            "rating": rt,
        })

    tz = ZoneInfo(spot.get("tz", "UTC"))
    end = times[-1] if times else now
    out = {
        "spot": spot,
        "generated_at": _iso(now),
        "model_grid": marine["grid"],
        "hours": hours,
        "days": daily_summary(hours, tz),
        "tides": [
            {"time": _iso(e["time"]), "ft": _r(e["ft"]), "type": e.get("type")}
            for e in (tides["hilo"] if tides else []) if now - timedelta(hours=12) <= e["time"] <= end
        ],
        "sun": wnd["sun"] if wnd else [],
        "buoy": _buoy_payload(buoy),
        "ensemble": {
            "stats": {k: {kk: _r(vv, 3) if isinstance(vv, float) else vv for kk, vv in v.items()} for k, v in ens["stats"].items()},
            "nudge": {**ens["nudge"], "time": _iso(ens["nudge"]["time"])} if ens["nudge"] else None,
            "verification": {
                "times": [_iso(t) for t in times],
                "members": {k: [_r(x) for x in v] for k, v in ens["members"].items()},
                "obs": {_iso(t): _r(v) for t, v in obs_hourly.items() if t >= times[0]},
            },
        },
    }
    if include_raw:
        out["raw_models"] = {
            m: [_r(x) for x in cols["wave_height"]]
            for m, cols in marine["models"].items() if "wave_height" in cols
        }
    return out


def _buoy_payload(buoy: dict | None) -> dict | None:
    if not buoy:
        return None
    lat = buoy["latest"]
    an = buoy["analysis"]
    return {
        "id": buoy["id"],
        "latest": {
            "time": _iso(lat["time"]), "hs_m": lat["hs"], "tp_s": lat["tp"], "tm_s": lat["tm"],
            "dir": lat["dir"], "wtmp_c": lat["wtmp"],
        } if lat else None,
        "partitions": [
            {k: _r(v, 2) for k, v in p.items()} for p in an["partitions"]
        ] if an else [],
        "spectrum": an["spectrum"] if an else None,
        "spectrum_time": _iso(an["time"]) if an else None,
    }


def daily_summary(hours: list[dict], tz: ZoneInfo) -> list[dict]:
    days: dict[str, list[dict]] = {}
    for h in hours:
        lt = datetime.fromisoformat(h["time"].replace("Z", "+00:00")).astimezone(tz)
        if 6 <= lt.hour <= 18:
            days.setdefault(lt.date().isoformat(), []).append({**h, "_hour": lt.hour})
    out = []
    for d, hs in days.items():
        best = max(hs, key=lambda h: h["rating"]["score"])
        am = [h for h in hs if h["_hour"] < 12]
        pm = [h for h in hs if h["_hour"] >= 12]

        def avg_rating(xs):
            if not xs:
                return None
            sc = sum(x["rating"]["score"] for x in xs) / len(xs)
            return {"score": round(sc, 2), "label": rating.label(sc)}

        top_swell = best["swells"][0] if best["swells"] else None
        out.append({
            "date": d,
            "face_ft_min": min(h["surf"]["face_ft_min"] for h in hs),
            "face_ft_max": max(h["surf"]["face_ft_max"] for h in hs),
            "best": {"time": best["time"], **best["rating"]},
            "am": avg_rating(am),
            "pm": avg_rating(pm),
            "primary_swell": top_swell,
            "wind_am": am[0]["wind"] if am and am[0]["wind"] else None,
        })
    return out
