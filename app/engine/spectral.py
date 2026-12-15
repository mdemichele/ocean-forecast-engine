"""Directional wave spectrum reconstruction and swell partitioning from buoy data.

1. **Maximum Entropy Method (MEM)** - Lygre & Krogstad (1986), "Maximum entropy estimation
   of the directional distribution in ocean wave spectra", J. Phys. Oceanogr. 16.
   Given the first four Fourier coefficients (a1, b1, a2, b2) a heave-pitch-roll buoy
   reports at each frequency, MEM gives the smoothest directional distribution D(f, theta)
   consistent with them. It resolves bimodal seas far better than the classic
   truncated-Fourier / cos-2s estimators.

2. **Watershed partitioning** - Gerling (1992); Hanson & Phillips (2001), "Automated
   analysis of ocean surface directional wave spectra", J. Atmos. Oceanic Technol. 18.
   Each spectral bin is linked to its steepest-ascent neighbour; bins that drain to the
   same peak form a partition (an individual swell train or wind sea). Partitions whose
   peaks are poorly separated are merged, and tiny ones are discarded.

Directions are nautical "coming from", degrees clockwise from true north.
"""
from __future__ import annotations

import math

import numpy as np

G = 9.80665
DTHETA_DEG = 5.0
THETAS = np.deg2rad(np.arange(0.0, 360.0, DTHETA_DEG))


def bin_widths(freq: np.ndarray) -> np.ndarray:
    """Bandwidth of each (possibly non-uniform) frequency bin."""
    f = np.asarray(freq, dtype=float)
    if f.size < 2:
        return np.ones_like(f) * 0.01
    edges = np.concatenate(([f[0] - (f[1] - f[0]) / 2], (f[1:] + f[:-1]) / 2, [f[-1] + (f[-1] - f[-2]) / 2]))
    return np.diff(edges)


def mem_distribution(alpha1, alpha2, r1, r2, thetas: np.ndarray = THETAS) -> np.ndarray:
    """MEM directional distribution D[f, theta] (each row integrates to 1 over theta, 1/rad)."""
    a1d = np.deg2rad(np.asarray(alpha1, dtype=float))
    a2d = np.deg2rad(np.asarray(alpha2, dtype=float))
    r1 = np.clip(np.asarray(r1, dtype=float), 0.0, 0.999)
    r2 = np.clip(np.asarray(r2, dtype=float), 0.0, 0.999)

    c1 = r1 * np.exp(1j * a1d)          # a1 + i b1
    c2 = r2 * np.exp(2j * a2d)          # a2 + i b2
    phi1 = (c1 - c2 * np.conj(c1)) / (1.0 - np.abs(c1) ** 2)
    phi2 = c2 - c1 * phi1
    num = (1.0 - phi1 * np.conj(c1) - phi2 * np.conj(c2)).real

    e1 = np.exp(-1j * thetas)[None, :]
    e2 = np.exp(-2j * thetas)[None, :]
    denom = np.abs(1.0 - phi1[:, None] * e1 - phi2[:, None] * e2) ** 2
    D = np.maximum(num[:, None], 1e-12) / (2.0 * np.pi * np.maximum(denom, 1e-12))

    # Numerical renormalisation (MEM is exact in theory; discretisation isn't).
    dth = 2.0 * np.pi / thetas.size
    norm = D.sum(axis=1, keepdims=True) * dth
    return D / np.where(norm > 0, norm, 1.0)


def directional_spectrum(freq, S, alpha1, alpha2, r1, r2) -> np.ndarray:
    """E[f, theta] in m^2 / Hz / rad."""
    S = np.nan_to_num(np.asarray(S, dtype=float), nan=0.0)
    return S[:, None] * mem_distribution(alpha1, alpha2, r1, r2)


def _smooth(E: np.ndarray) -> np.ndarray:
    """3x3 box smoothing, periodic in direction, to suppress noise peaks before watershed."""
    P = np.pad(E, ((1, 1), (0, 0)), mode="edge")
    acc = np.zeros_like(E)
    for di in (-1, 0, 1):
        rows = P[1 + di: 1 + di + E.shape[0]]
        for dj in (-1, 0, 1):
            acc += np.roll(rows, dj, axis=1)
    return acc / 9.0


_OFFSETS = [(di, dj) for di in (-1, 0, 1) for dj in (-1, 0, 1) if (di, dj) != (0, 0)]


def _shift(A: np.ndarray, di: int, dj: int, fill: float) -> np.ndarray:
    """B[i, j] = A[i + di, j + dj], periodic in j, ``fill`` beyond the frequency edges."""
    B = np.roll(A, -dj, axis=1)
    if di == 0:
        return B
    out = np.full_like(B, fill)
    if di > 0:
        out[:-di] = B[di:]
    else:
        out[-di:] = B[:di]
    return out


def watershed(E: np.ndarray, floor_frac: float = 1e-3) -> np.ndarray:
    """Label each bin with the spectral peak it drains to (steepest ascent, 8-connected).

    Bins below ``floor_frac`` of the spectral maximum are background (label -1); without
    this every flat zero-energy bin would become its own "peak".
    """
    nf, nt = E.shape
    idx = np.arange(nf * nt).reshape(nf, nt)
    best_val, best_idx = E.copy(), idx.copy()
    for di, dj in _OFFSETS:
        v = _shift(E, di, dj, -np.inf)
        n = _shift(idx, di, dj, -1)
        better = v > best_val
        best_val = np.where(better, v, best_val)
        best_idx = np.where(better, n, best_idx)
    root = best_idx.ravel()
    while True:  # pointer jumping until every bin points at its peak
        nxt = root[root]
        if np.array_equal(nxt, root):
            break
        root = nxt
    _, labels = np.unique(root, return_inverse=True)
    labels = labels.reshape(nf, nt)
    labels[E < floor_frac * E.max()] = -1
    return labels


def _saddles(E: np.ndarray, labels: np.ndarray) -> dict[tuple[int, int], float]:
    """Highest pass (max over shared edges of min(E_a, E_b)) between each adjacent label pair."""
    A, B, V = [], [], []
    for di, dj in _OFFSETS:
        lb = _shift(labels, di, dj, -1)
        eb = _shift(E, di, dj, -np.inf)
        m = (labels >= 0) & (labels < lb)
        A.append(labels[m]); B.append(lb[m]); V.append(np.minimum(E[m], eb[m]))
    a, b, v = np.concatenate(A), np.concatenate(B), np.concatenate(V)
    if a.size == 0:
        return {}
    key = a.astype(np.int64) * (labels.max() + 1) + b
    uk, inv = np.unique(key, return_inverse=True)
    best = np.full(uk.size, -np.inf)
    np.maximum.at(best, inv, v)
    n = labels.max() + 1
    return {(int(k // n), int(k % n)): float(x) for k, x in zip(uk, best)}


def _merge(E: np.ndarray, labels: np.ndarray, freq: np.ndarray, saddle_ratio: float = 0.65) -> np.ndarray:
    """Merge partitions that are not clearly separated (after Hanson & Phillips 2001).

    Two adjacent partitions merge if the highest pass between them is at least
    ``saddle_ratio`` of the smaller peak, or if their peaks are close in direction
    (<= 30 deg) and frequency (<= 15 % for swell, <= 35 % in the wind-sea band > 0.1 Hz,
    where a single growing sea often shows several noisy peaks).
    """
    nt = E.shape[1]
    labels = labels.copy()
    while True:
        ids = np.unique(labels[labels >= 0])
        valid = labels.ravel() >= 0
        flatE = np.where(valid, E.ravel(), -np.inf)
        flatL = labels.ravel()
        order = np.lexsort((-flatE, flatL))
        first = order[np.r_[0, np.flatnonzero(np.diff(flatL[order])) + 1]]
        peaks = {int(flatL[k]): np.unravel_index(k, E.shape) for k in first}
        best = None
        for (a, b), sv in _saddles(E, labels).items():
            pa, pb = peaks[a], peaks[b]
            ea, eb = E[pa], E[pb]
            ddir = abs((pa[1] - pb[1] + nt / 2) % nt - nt / 2) * (360.0 / nt)
            fa, fb = freq[pa[0]], freq[pb[0]]
            ftol = 0.35 if min(fa, fb) > 0.1 else 0.15
            close = ddir <= 30 and abs(fa - fb) / max(fa, fb) <= ftol
            ratio = sv / max(min(ea, eb), 1e-12)
            if close or ratio >= saddle_ratio:
                score = ratio + (1.0 if close else 0.0)
                if best is None or score > best[0]:
                    best = (score, a, b)
        if best is None or ids.size <= 1:
            return labels
        _, a, b = best
        keep, drop = (a, b) if E[peaks[a]] >= E[peaks[b]] else (b, a)
        labels[labels == drop] = keep


def partition(freq, E: np.ndarray, min_hs: float = 0.12, max_parts: int = 5) -> list[dict]:
    """Partition E[f, theta] into swell trains. Returns list sorted by Hs, largest first."""
    freq = np.asarray(freq, dtype=float)
    df = bin_widths(freq)
    dth = 2.0 * np.pi / E.shape[1]
    Es = _smooth(E)
    labels = _merge(Es, watershed(Es), freq)

    parts = []
    for k in np.unique(labels[labels >= 0]):
        mask = labels == k
        Ek = np.where(mask, E, 0.0)
        m0 = float((Ek * df[:, None]).sum() * dth)
        hs = 4.0 * math.sqrt(max(m0, 0.0))
        if hs < min_hs:
            continue
        Sf = (Ek * dth).sum(axis=1)
        ip = int(np.argmax(Sf))
        # Parabolic refinement of the peak frequency.
        fp = freq[ip]
        if 0 < ip < len(freq) - 1:
            y0, y1, y2 = Sf[ip - 1], Sf[ip], Sf[ip + 1]
            den = y0 - 2 * y1 + y2
            if den < 0:
                fp = freq[ip] + 0.5 * (y0 - y2) / den * (freq[ip + 1] - freq[ip - 1]) / 2
        m1 = float((Sf * df * freq).sum())
        Dth = (Ek * df[:, None]).sum(axis=0)
        s, c = float((Dth * np.sin(THETAS)).sum()), float((Dth * np.cos(THETAS)).sum())
        mean_dir = math.degrees(math.atan2(s, c)) % 360
        r = math.hypot(s, c) / max(float(Dth.sum()), 1e-12)
        spread = math.degrees(math.sqrt(max(2 * (1 - r), 0.0)))
        parts.append({
            "hs": hs,
            "tp": 1.0 / fp if fp > 0 else None,
            "tm": m0 / m1 if m1 > 0 else None,
            "dir": mean_dir,
            "spread": spread,
            "energy_frac": None,
        })
    parts.sort(key=lambda p: p["hs"], reverse=True)
    total = sum(p["hs"] ** 2 for p in parts) or 1.0
    for p in parts:
        p["energy_frac"] = p["hs"] ** 2 / total
    return parts[:max_parts]


def analyze_record(rec: dict) -> dict:
    """Full buoy analysis: bulk params + MEM spectrum + partitions for one spectral record."""
    freq = np.asarray(rec["freq"], dtype=float)
    S = np.asarray(rec["S"], dtype=float)
    E = directional_spectrum(freq, S, rec["alpha1"], rec["alpha2"], rec["r1"], rec["r2"])
    df = bin_widths(freq)
    m0 = float((S * df).sum())
    ip = int(np.argmax(S))
    return {
        "time": rec["time"],
        "hs": 4 * math.sqrt(max(m0, 0)),
        "tp": 1 / freq[ip],
        "partitions": partition(freq, E),
        "spectrum": {
            "freq": freq.round(4).tolist(),
            "S": S.round(4).tolist(),
            "dir_deg": np.rad2deg(THETAS).tolist(),
            # Downsample the 2-D spectrum for transport: every 2nd direction (10 deg).
            "E": np.round(E[:, ::2], 4).tolist(),
        },
    }


def wave_power_kw_per_m(hs: float, te: float) -> float:
    """Deep-water wave energy flux P = rho g^2 Hs^2 Te / (64 pi), in kW per metre of crest."""
    rho = 1025.0
    return rho * G ** 2 * hs ** 2 * te / (64 * math.pi) / 1000.0
