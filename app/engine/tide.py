"""Tide curve from NOAA high/low predictions.

Between consecutive extrema the curve is the classic half-cosine interpolation,
h(t) = h1 + (h2 - h1) * (1 - cos(pi * x)) / 2 with x = (t - t1) / (t2 - t1).
This is how NOAA itself derives heights at subordinate stations.
"""
from __future__ import annotations

import math
from datetime import datetime

import numpy as np


def curve(hilo: list[dict], times: list[datetime]) -> dict[datetime, dict]:
    if len(hilo) < 2:
        return {}
    ext = sorted(hilo, key=lambda e: e["time"])
    vals = np.array([e["ft"] for e in ext])
    lo_q, hi_q = float(np.percentile(vals, 25)), float(np.percentile(vals, 75))
    out = {}
    j = 0
    for t in times:
        while j < len(ext) - 2 and ext[j + 1]["time"] <= t:
            j += 1
        a, b = ext[j], ext[j + 1]
        if not (a["time"] <= t <= b["time"]):
            continue
        x = (t - a["time"]).total_seconds() / max((b["time"] - a["time"]).total_seconds(), 1)
        h = a["ft"] + (b["ft"] - a["ft"]) * (1 - math.cos(math.pi * x)) / 2
        level = float(np.clip((h - lo_q) / max(hi_q - lo_q, 0.1), 0.0, 1.0))
        out[t] = {
            "ft": h,
            "trend": "rising" if b["ft"] > a["ft"] else "falling",
            "level": level,
            "category": "low" if level < 0.33 else ("high" if level > 0.67 else "mid"),
        }
    return out
