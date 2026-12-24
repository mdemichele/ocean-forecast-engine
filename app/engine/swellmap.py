"""Swell field around Maui for the map page.

Samples one wave model (NOAA GFS-Wave 0.16 deg, the only one here with a wind sea plus three
swell partitions) at open-water points around the island. A model numbers its partitions per
grid point, so "primary swell" north of Maui may be a different wave train from "primary
swell" south of it. ``group`` matches partitions across points by direction and period, so
the map can draw and label each wave train once.

These are raw open-ocean model values: no buoy correction and no breaking transform.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from ..sources import openmeteo
from .surf import ang_diff

# Every second 0.16 deg model cell around Maui Nui, at least 5 km off any coast.
POINTS = [
    (20.16, -157.44), (20.16, -157.12), (20.16, -156.80), (20.16, -156.48), (20.16, -156.16),
    (20.48, -157.44), (20.48, -157.12), (20.48, -156.80), (20.48, -156.48), (20.48, -156.16),
    (20.48, -155.84), (20.48, -155.52),
    (20.80, -157.44), (20.80, -157.12), (20.80, -155.84), (20.80, -155.52),
    (21.12, -157.44), (21.12, -156.48), (21.12, -156.16), (21.12, -155.84), (21.12, -155.52),
    (21.44, -157.44), (21.44, -157.12), (21.44, -156.80), (21.44, -156.48), (21.44, -156.16),
    (21.44, -155.84), (21.44, -155.52),
]

PARTITIONS = {
    "swell_1": "swell_wave", "swell_2": "secondary_swell_wave",
    "swell_3": "tertiary_swell_wave", "wind_wave": "wind_wave",
}
STEP_HOURS = 3
FORECAST_DAYS = 8
MIN_HS = 0.15       # m, smaller trains are noise on a map
MAX_DIR_DIFF = 35.0  # deg
MAX_TP_DIFF = 3.0    # s
MIN_POINTS = 3       # a train seen at fewer points is dropped from the summary


def group(parts: list[dict]) -> list[dict]:
    """Cluster partitions from many points into wave trains, most energetic first.

    Sets ``train`` on every partition: an index into the returned list, or None.
    """
    clusters: list[dict] = []
    for p in sorted(parts, key=lambda p: p["hs"] ** 2 * p["tp"], reverse=True):
        p["train"] = None
        near = [c for c in clusters
                if abs(ang_diff(p["dir"], c["dir"])) <= MAX_DIR_DIFF and abs(p["tp"] - c["tp"]) <= MAX_TP_DIFF]
        if near:
            c = min(near, key=lambda c: abs(ang_diff(p["dir"], c["dir"])) / MAX_DIR_DIFF + abs(p["tp"] - c["tp"]) / MAX_TP_DIFF)
        else:
            c = {"members": [], "dir": p["dir"], "tp": p["tp"]}
            clusters.append(c)
        c["members"].append(p)
        w = [m["hs"] ** 2 for m in c["members"]]
        c["tp"] = sum(a * m["tp"] for a, m in zip(w, c["members"])) / sum(w)
        x = sum(a * math.sin(math.radians(m["dir"])) for a, m in zip(w, c["members"]))
        y = sum(a * math.cos(math.radians(m["dir"])) for a, m in zip(w, c["members"]))
        c["dir"] = math.degrees(math.atan2(x, y)) % 360

    kept = [c for c in clusters if len({m["pt"] for m in c["members"]}) >= MIN_POINTS]
    kept.sort(key=lambda c: max(m["hs"] for m in c["members"]) ** 2 * c["tp"], reverse=True)
    out = []
    for i, c in enumerate(kept):
        for m in c["members"]:
            m["train"] = i
        out.append({
            "dir": round(c["dir"]) % 360,
            "tp_s": round(c["tp"], 1),
            # The largest height is the least island-shadowed one.
            "hs_m": round(max(m["hs"] for m in c["members"]), 2),
        })
    return out


def _column(hourly: dict, var: str, n: int) -> list:
    """A variable's values, whether or not the API added the model name to the column."""
    return hourly.get(var) or hourly.get(f"{var}_{openmeteo.MAP_MODEL}") or [None] * n


def build(locations: list[dict], now: datetime) -> dict:
    """Turn Open-Meteo's per-location responses into 3-hourly frames."""
    times = openmeteo.parse_times(locations[0]["hourly"]["time"])
    start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=now.hour % STEP_HOURS)
    frames = []
    for i, t in enumerate(times):
        if t < start or t.hour % STEP_HOURS:
            continue
        parts = []
        energy: dict[int, float] = {}  # point -> sum of hs^2 over every partition, small ones too
        for pt, loc in enumerate(locations):
            for kind, var in PARTITIONS.items():
                hs, tp, d = (_column(loc["hourly"], f"{var}_{f}", len(times))[i]
                             for f in ("height", "period", "direction"))
                if hs is not None:
                    energy[pt] = energy.get(pt, 0.0) + hs ** 2
                if hs is None or tp is None or d is None or hs < MIN_HS or tp <= 0:
                    continue
                parts.append({"pt": pt, "type": kind, "hs": hs, "tp": tp, "dir": d})
        if not parts:
            continue
        trains = group(parts)
        frames.append({
            "time": t.strftime("%Y-%m-%dT%H:%MZ"),
            "swells": trains,
            # All waves at each point combined. None where the model has no data.
            "hs_m": [round(math.sqrt(energy[k]), 2) if k in energy else None for k in range(len(locations))],
            "arrows": [{"pt": p["pt"], "train": p["train"], "hs_m": round(p["hs"], 2),
                        "tp_s": round(p["tp"], 1), "dir": round(p["dir"]) % 360}
                       for p in parts if p["train"] is not None],
        })
    return {
        "generated_at": now.strftime("%Y-%m-%dT%H:%MZ"),
        "model": openmeteo.MAP_MODEL,
        "tz": "Pacific/Honolulu",
        "points": [{"lat": loc["latitude"], "lon": loc["longitude"]} for loc in locations],
        "frames": frames,
    }


async def maui() -> dict:
    out = build(await openmeteo.marine_points(POINTS, FORECAST_DAYS), datetime.now(timezone.utc))
    if not out["frames"]:
        raise RuntimeError("wave model returned no swell data")
    return out
