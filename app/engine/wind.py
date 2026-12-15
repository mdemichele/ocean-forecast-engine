"""Multi-model wind ensemble and spot-relative wind classification.

Members: ECMWF IFS, ECMWF AIFS (machine-learning), NOAA GFS, DWD ICON, UK Met Office,
Meteo-France, JMA and CMC GEM, whichever cover the point. Direction is a vector
(u, v) mean; speed is the scalar mean of member speeds, because a vector mean would
artificially shrink speed when members disagree on direction.
"""
from __future__ import annotations

import math
from datetime import datetime

import numpy as np

from .surf import ang_diff


def _arr(xs) -> np.ndarray:
    return np.array([np.nan if x is None else float(x) for x in xs], dtype=float)


def build(times: list[datetime], wind: dict) -> dict[datetime, dict]:
    index = {t: i for i, t in enumerate(wind["times"])}
    speeds, dirs, gusts, names = [], [], [], []
    for name, cols in wind["models"].items():
        if "wind_speed_10m" not in cols or "wind_direction_10m" not in cols:
            continue
        names.append(name)
        speeds.append(_arr(cols["wind_speed_10m"]))
        dirs.append(_arr(cols["wind_direction_10m"]))
        gusts.append(_arr(cols.get("wind_gusts_10m", [None] * len(wind["times"]))))
    if not names:
        return {}
    S, D, Gu = np.vstack(speeds), np.vstack(dirs), np.vstack(gusts)
    rad = np.deg2rad(D)
    U, V = -S * np.sin(rad), -S * np.cos(rad)  # wind blowing *to*

    out = {}
    for t in times:
        i = index.get(t)
        if i is None:
            continue
        s = S[:, i]
        ok = ~np.isnan(s) & ~np.isnan(D[:, i])
        if not ok.any():
            continue
        u, v = np.nanmean(U[ok, i]), np.nanmean(V[ok, i])
        g = Gu[:, i]
        out[t] = {
            "speed_kn": float(np.mean(s[ok])),
            "gust_kn": float(np.nanmean(g)) if (~np.isnan(g)).any() else None,
            "dir": float((math.degrees(math.atan2(-u, -v))) % 360),
            "spread_kn": float(np.std(s[ok])),
            "n_members": int(ok.sum()),
        }
    return out


def classify(speed_kn: float, direction: float, offshore_dir: float) -> dict:
    """Relationship of the wind to the break, plus a 0..1 quality score."""
    delta = abs(ang_diff(direction, offshore_dir))
    if speed_kn < 4:
        label = "glassy"
    elif delta <= 45:
        label = "offshore"
    elif delta <= 67.5:
        label = "cross-offshore"
    elif delta <= 112.5:
        label = "cross-shore"
    elif delta <= 135:
        label = "cross-onshore"
    else:
        label = "onshore"
    onshoreness = (1.0 - math.cos(math.radians(delta))) / 2.0  # 0 offshore .. 1 onshore
    excess = float(np.clip((speed_kn - 4.0) / 15.0, 0.0, 1.0))
    score = 1.0 - excess * (0.2 + 0.8 * onshoreness)
    if label in ("offshore", "cross-offshore") and speed_kn > 25:
        score -= min(0.3, (speed_kn - 25) / 40)  # very strong offshores hold waves up / chop the face
    return {"relation": label, "score": float(np.clip(score, 0.0, 1.0))}
