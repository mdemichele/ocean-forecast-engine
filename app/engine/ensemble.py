"""Multi-model wave ensemble with buoy-based bias correction and nowcast blending.

Approach (a lightweight Model Output Statistics / analog-ensemble hybrid):

1. **Hindcast verification.** Each wave model is requested with ``past_days`` of
   hindcast. Its significant wave height is paired hour-by-hour with the nearest NDBC
   buoy's observations.

2. **Per-model multiplicative bias.** A least-squares ratio through the origin
   ``b = sum(m*o) / sum(m^2)`` is computed and shrunk toward 1 with a Bayesian-style
   prior worth ``PRIOR_HOURS`` of data (so a few hours of data can't swing it far).
   Wave-model Hs errors are dominantly multiplicative (scale with sea state), which is why
   a ratio rather than an offset is used. The correction relaxes back toward 1 with
   lead time (e-folding ``BIAS_TAU_H``), because error regimes are themselves transient.

3. **Skill weighting.** Members are weighted by inverse bias-corrected mean-square error,
   ``w_k ~ 1 / (MSE_k + eps)``. That is the optimal linear combination for unbiased,
   independent errors (BMA-lite). Without a buoy, members are equally weighted.

4. **Nowcast blending.** The ratio between the latest buoy observation and the
   ensemble at that hour is applied as a multiplicative nudge that decays with
   e-folding ``NUDGE_TAU_H`` hours, giving a seamless blend from "what the buoy sees now"
   into the model forecast.

5. **Uncertainty.** The weighted spread of the corrected members gives a plus or minus
   one sigma band, widened by the members' verified RMSE.

Partitioned swell output (wind sea + up to 3 swells) comes from the highest-weighted
model that provides partitions. Partition heights are rescaled so their combined energy
(sum of Hs^2) equals the corrected ensemble Hs, so the spectral shape comes from the
partition model and the overall energy from the full ensemble.
"""
from __future__ import annotations

import math
from datetime import datetime

import numpy as np

PRIOR_HOURS = 12.0
BIAS_TAU_H = 120.0
NUDGE_TAU_H = 12.0
MIN_PAIRS = 6
BIAS_CLIP = (0.6, 1.6)

PARTITION_KEYS = [
    ("wind_wave", "wind_wave_height", "wind_wave_period", "wind_wave_direction"),
    ("swell_1", "swell_wave_height", "swell_wave_period", "swell_wave_direction"),
    ("swell_2", "secondary_swell_wave_height", "secondary_swell_wave_period", "secondary_swell_wave_direction"),
    ("swell_3", "tertiary_swell_wave_height", "tertiary_swell_wave_period", "tertiary_swell_wave_direction"),
]

# Preference among partition-capable models when skill can't separate them (higher-res first).
PARTITION_PREFERENCE = ["ncep_gfswave016", "meteofrance_wave", "ncep_gfswave025"]


def _arr(xs) -> np.ndarray:
    return np.array([np.nan if x is None else float(x) for x in xs], dtype=float)


def verify(times: list[datetime], hs_model: np.ndarray, obs: dict[datetime, float], now: datetime) -> dict:
    """Pair model hindcast with observations and compute bias/skill statistics."""
    m, o = [], []
    for t, v in zip(times, hs_model):
        if t > now or np.isnan(v):
            continue
        ob = obs.get(t)
        if ob is not None:
            m.append(v)
            o.append(ob)
    n = len(m)
    if n < MIN_PAIRS:
        return {"n": n, "bias_ratio": 1.0, "rmse_raw": None, "rmse_corrected": None, "mean_error": None}
    m_, o_ = np.array(m), np.array(o)
    b_ls = float((m_ * o_).sum() / max((m_ ** 2).sum(), 1e-9))
    b = 1.0 + (b_ls - 1.0) * n / (n + PRIOR_HOURS)
    b = float(np.clip(b, *BIAS_CLIP))
    return {
        "n": n,
        "bias_ratio": b,
        "mean_error": float((m_ - o_).mean()),
        "rmse_raw": float(np.sqrt(((m_ - o_) ** 2).mean())),
        "rmse_corrected": float(np.sqrt(((b * m_ - o_) ** 2).mean())),
        "corr": float(np.corrcoef(m_, o_)[0, 1]) if n > 2 and m_.std() > 0 and o_.std() > 0 else None,
    }


def build(
    times: list[datetime],
    models: dict[str, dict[str, list]],
    obs_hourly: dict[datetime, float] | None,
    now: datetime,
) -> dict:
    """Build the corrected ensemble. Returns arrays aligned with ``times``."""
    obs_hourly = obs_hourly or {}
    lead_h = np.array([(t - now).total_seconds() / 3600.0 for t in times])
    members, stats = {}, {}

    rejected = {}
    for name, cols in models.items():
        if "wave_height" not in cols:
            continue
        hs = _arr(cols["wave_height"])
        hs[hs <= 0.01] = np.nan  # exact zeros are missing data, never a real open-ocean sea state
        if np.isnan(hs).all():
            continue
        st = verify(times, hs, obs_hourly, now)
        # Quality control: a member whose hindcast fails verification badly (bias pinned
        # at the clip limit and little or no correlation with the buoy) is dropped.
        if st["rmse_corrected"] is not None and (
            st["bias_ratio"] in BIAS_CLIP and (st.get("corr") is None or st["corr"] < 0.3)
        ):
            rejected[name] = {**st, "weight": 0.0, "rejected": True}
            continue
        decay = np.exp(-np.clip(lead_h, 0, None) / BIAS_TAU_H)
        factor = 1.0 + (st["bias_ratio"] - 1.0) * decay
        members[name] = hs * factor
        stats[name] = st

    if not members:
        raise ValueError("no wave model data available for this location")

    # Inverse-MSE weights (equal if unverified).
    verified = {k: s for k, s in stats.items() if s["rmse_corrected"] is not None}
    weights = {}
    for k in members:
        if verified:
            r = stats[k]["rmse_corrected"]
            # Unverified member in a verified set gets the worst verified score.
            r = r if r is not None else max(s["rmse_corrected"] for s in verified.values())
            weights[k] = 1.0 / (r ** 2 + 0.01)
        else:
            weights[k] = 1.0
    wsum = sum(weights.values())
    weights = {k: v / wsum for k, v in weights.items()}
    for k in stats:
        stats[k]["weight"] = weights[k]
    stats.update(rejected)

    M = np.vstack([members[k] for k in members])
    W = np.array([weights[k] for k in members])[:, None] * ~np.isnan(M)
    Wn = W / np.where(W.sum(axis=0) > 0, W.sum(axis=0), np.nan)
    Mz = np.nan_to_num(M)
    mean = (Wn * Mz).sum(axis=0)
    var = (Wn * (Mz - mean) ** 2).sum(axis=0)
    n_members = (~np.isnan(M)).sum(axis=0)
    mean[n_members == 0] = np.nan

    # Nowcast nudge toward the latest buoy observation.
    nudge = None
    past_obs = sorted((t, v) for t, v in obs_hourly.items() if t <= now)
    if past_obs:
        t_obs, v_obs = past_obs[-1]
        if t_obs in times:
            i0 = times.index(t_obs)
            if not np.isnan(mean[i0]) and mean[i0] > 0.05:
                ratio = float(np.clip(v_obs / mean[i0], 0.5, 2.0))
                dt = np.array([(t - t_obs).total_seconds() / 3600.0 for t in times])
                expo = np.where(dt >= 0, np.exp(-dt / NUDGE_TAU_H), 0.0)
                mean = mean * ratio ** expo
                nudge = {"time": t_obs, "obs_hs": v_obs, "ratio": ratio}

    verified_rmse = (
        math.sqrt(sum(weights[k] * stats[k]["rmse_corrected"] ** 2 for k in verified) / sum(weights[k] for k in verified))
        if verified else 0.0
    )
    # Spread grows with lead time; verified RMSE is a floor near t0 that grows ~ sqrt(lead).
    rmse_term = verified_rmse * np.sqrt(1.0 + np.clip(lead_h, 0, None) / 48.0)
    sigma = np.sqrt(var + rmse_term ** 2)

    return {
        "hs": mean,
        "sigma": sigma,
        "n_members": n_members,
        "members": members,
        "stats": stats,
        "weights": weights,
        "nudge": nudge,
    }


def partitions(times: list[datetime], models: dict[str, dict[str, list]], weights: dict[str, float],
               hs_ens: np.ndarray) -> tuple[list[list[dict]], list[str | None]]:
    """Per-hour list of partitions, energy-rescaled to the ensemble Hs."""
    capable = [m for m in models if "swell_wave_height" in models[m]]
    capable.sort(key=lambda m: (-weights.get(m, 0.0), PARTITION_PREFERENCE.index(m) if m in PARTITION_PREFERENCE else 99))

    out, src = [], []
    for i in range(len(times)):
        parts, used = [], None
        for m in capable:
            cols = models[m]
            cand = []
            for label, kh, kt, kd in PARTITION_KEYS:
                h = cols.get(kh, [None] * len(times))[i]
                t = cols.get(kt, [None] * len(times))[i]
                d = cols.get(kd, [None] * len(times))[i]
                if h is None or t is None or d is None or h < 0.05 or t <= 0:
                    continue
                cand.append({"type": label, "hs": float(h), "tp": float(t), "dir": float(d)})
            if cand:
                parts, used = cand, m
                break
        tot = math.sqrt(sum(p["hs"] ** 2 for p in parts)) if parts else 0.0
        target = hs_ens[i]
        if parts and tot > 0 and not math.isnan(target):
            k = target / tot
            for p in parts:
                p["hs"] *= k
        parts.sort(key=lambda p: p["hs"], reverse=True)
        out.append(parts)
        src.append(used)
    return out, src
