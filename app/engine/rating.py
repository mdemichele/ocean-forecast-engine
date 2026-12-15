"""Surf quality rating (0-10) and conventional labels.

rating = 10 * size^0.60 * wind^0.50 * period^0.35 * tide^0.10

A weighted geometric mean: any factor near zero (flat, blown out) pulls the whole rating
down, the way surfers judge conditions.
"""
from __future__ import annotations

import numpy as np

LABELS = [
    (0.5, "Flat"),
    (1.5, "Very Poor"),
    (2.5, "Poor"),
    (3.5, "Poor to Fair"),
    (4.5, "Fair"),
    (5.5, "Fair to Good"),
    (6.5, "Good"),
    (7.5, "Very Good"),
    (8.5, "Good to Epic"),
    (11, "Epic"),
]


def size_score(face_ft: float, ideal: list[float]) -> float:
    lo, hi = ideal
    if face_ft < 1.0:
        return 0.0
    if face_ft < lo:
        return float(0.45 * (face_ft / lo) ** 1.5)
    if face_ft <= hi:
        # 0.45 at the bottom of the break's ideal range rising to 1.0 at the top:
        # "epic" needs the break to be properly working, not just clean.
        x = (face_ft - lo) / max(hi - lo, 0.1)
        return float(0.45 + 0.55 * x)
    return float(max(0.3, 1.0 - 0.6 * (face_ft - hi) / hi))


def period_score(tp: float | None) -> float:
    if tp is None:
        return 0.5
    return float(np.clip((tp - 5.0) / 9.0, 0.25, 1.0))


def tide_score(level: float | None, pref: str) -> float:
    if level is None or pref == "any":
        return 1.0
    if pref == "low":
        return 1.0 - 0.5 * level
    if pref == "high":
        return 0.5 + 0.5 * level
    return 1.0 - 0.8 * abs(level - 0.5)  # mid


def rate(face_ft_mid: float, ideal: list[float], wind_score: float, tp: float | None,
         tide_level: float | None, tide_pref: str) -> dict:
    s = size_score(face_ft_mid, ideal)
    p = period_score(tp)
    t = tide_score(tide_level, tide_pref)
    r = 10.0 * (s ** 0.60) * (wind_score ** 0.50) * (p ** 0.35) * (t ** 0.10)
    return {
        "score": round(float(r), 2),
        "label": label(r),
        "components": {"size": round(s, 3), "wind": round(wind_score, 3), "period": round(p, 3), "tide": round(t, 3)},
    }


def label(score: float) -> str:
    for th, name in LABELS:
        if score < th:
            return name
    return LABELS[-1][1]
