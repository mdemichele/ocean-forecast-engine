"""Deep-water swell -> breaking surf height at a specific break.

For every swell partition (Hs, Tp, direction) we:

1. **Expose** it to the break: integrate a Gaussian directional spread (sigma = 15 deg
   for groundswell, 30 deg for short-period wind sea) against
   (a) the break's swell window, with soft 12 deg edges approximating island shadowing
       and diffraction, and
   (b) a refraction/obliquity term cos(theta - facing). Energy reaching the shore scales
       with the cosine of incidence angle, so height scales with its square root.
2. **Calibrate** with the spot's ``gain`` (reef focusing, shelf width) - tune per break.
3. **Break** it with the Komar & Gaudiano (1979) empirical breaker-height formula, a
   standard deep-water-to-breaking transform that includes shoaling and period dependence:

        H_b = 0.39 * g^(1/5) * (T * H0^2)^(2/5)

   So a 14 s swell breaks noticeably bigger than an 8 s swell of the same deep-water
   height, which is exactly what surfers see.
4. **Combine** partitions in energy: H_b,total = sqrt(sum H_b,i^2).

Face-height range: the lower bound is the significant breaker height. The upper bound is
the average of the highest 10 % of waves (1.27 x significant under a Rayleigh distribution),
i.e. the "sets".
"""
from __future__ import annotations

import math

import numpy as np

G = 9.80665
M_TO_FT = 3.28084
H110_RATIO = 1.27  # H_1/10 / H_s for Rayleigh-distributed heights

_OFFSETS = np.linspace(-2.5, 2.5, 21)  # in units of sigma
_W = np.exp(-0.5 * _OFFSETS ** 2)
_W /= _W.sum()


def ang_diff(a: float, b: float) -> float:
    """Smallest signed difference a - b in degrees, in (-180, 180]."""
    return (a - b + 180.0) % 360.0 - 180.0


def window_factor(direction: float, window: list[float], taper: float = 12.0) -> float:
    """0..1 admittance of a swell direction through the break's window (soft edges)."""
    start, end = window
    width = (end - start) % 360.0 or 360.0
    if width >= 360.0:
        return 1.0
    rel = (direction - start) % 360.0
    if rel <= width:
        d = min(rel, width - rel)            # distance inside the window
    else:
        d = -min(rel - width, 360.0 - rel)   # distance outside (negative)
    return float(np.clip(0.5 + d / (2 * taper), 0.0, 1.0))


def exposure(direction: float, spot: dict, spread_deg: float) -> float:
    """Height multiplier from window + obliquity, integrated over directional spread."""
    energy = 0.0
    for off, w in zip(_OFFSETS * spread_deg, _W):
        d = direction + off
        wf = window_factor(d, spot["window"])
        if wf <= 0:
            continue
        cos_inc = math.cos(math.radians(ang_diff(d, spot["facing"])))
        energy += w * wf * max(cos_inc, 0.08)  # small floor: refraction wraps some energy in
    return math.sqrt(energy)


def komar_gaudiano(h0: float, period: float) -> float:
    """Significant breaking height (m) from deep-water height h0 (m) and period (s)."""
    if h0 <= 0 or period <= 0:
        return 0.0
    return 0.39 * G ** 0.2 * (period * h0 ** 2) ** 0.4


def breaking_partition(p: dict, spot: dict) -> dict:
    spread = 30.0 if (p.get("type") == "wind_wave" or p["tp"] < 9) else 15.0
    k = exposure(p["dir"], spot, spread)
    h0 = p["hs"] * k * spot.get("gain", 1.0)
    hb = komar_gaudiano(h0, p["tp"])
    return {**p, "exposure": k, "hb_m": hb, "face_ft": hb * M_TO_FT}


def surf_at_spot(parts: list[dict], spot: dict) -> dict:
    """Breaking surf from a list of deep-water partitions."""
    broken = sorted((breaking_partition(p, spot) for p in parts), key=lambda b: b["hb_m"], reverse=True)
    hb = math.sqrt(sum(b["hb_m"] ** 2 for b in broken))
    face_lo = hb * M_TO_FT
    face_hi = face_lo * H110_RATIO
    primary = max(broken, key=lambda b: b["hb_m"], default=None)
    return {
        "face_ft_min": face_lo,
        "face_ft_max": face_hi,
        "hawaiian_ft_min": face_lo / 2.0,
        "hawaiian_ft_max": face_hi / 2.0,
        "partitions": broken,
        "primary": primary,
    }
