"""NOAA National Data Buoy Center realtime feeds.

* ``{id}.txt``        - standard meteorological / bulk wave observations (45 days)
* ``{id}.data_spec``  - non-directional spectral density S(f) [m^2/Hz]
* ``{id}.swdir``      - mean wave direction alpha1(f) [deg true, coming from]
* ``{id}.swdir2``     - principal wave direction alpha2(f)
* ``{id}.swr1/.swr2`` - first / second normalized Fourier coefficients r1(f), r2(f)

The directional files let us reconstruct the full 2-D spectrum E(f, theta) with the
Maximum Entropy Method and partition it into individual swell trains (see engine/spectral.py).
"""
from __future__ import annotations

import asyncio
import math
import re
from datetime import datetime, timedelta, timezone

from .http import fetch

BASE = "https://www.ndbc.noaa.gov/data/realtime2"
BUOY_TTL = 10 * 60

_PAIR = re.compile(r"([-\d.]+)\s*\(([\d.]+)\)")


def _num(tok: str) -> float | None:
    if tok in ("MM", "999", "99.0", "999.0", "9999.0", "99.00"):
        return None
    try:
        return float(tok)
    except ValueError:
        return None


def parse_stdmet(text: str) -> list[dict]:
    """Parse ``{id}.txt``. Returns newest-first records with SI units."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines or not lines[0].startswith("#"):
        return []
    header = lines[0].lstrip("#").split()
    out = []
    for ln in lines[2:]:
        tok = ln.split()
        if len(tok) < len(header):
            continue
        row = dict(zip(header, tok))
        try:
            t = datetime(int(row["YY"]), int(row["MM"]), int(row["DD"]), int(row["hh"]), int(row["mm"]),
                         tzinfo=timezone.utc)
        except (KeyError, ValueError):
            continue
        out.append({
            "time": t,
            "hs": _num(row.get("WVHT", "MM")),
            "tp": _num(row.get("DPD", "MM")),
            "tm": _num(row.get("APD", "MM")),
            "dir": _num(row.get("MWD", "MM")),
            "wind_dir": _num(row.get("WDIR", "MM")),
            "wind_speed_kn": (lambda v: v * 1.943844 if v is not None else None)(_num(row.get("WSPD", "MM"))),
            "wtmp": _num(row.get("WTMP", "MM")),
        })
    return out


def parse_spectral(text: str) -> list[tuple[datetime, list[float], list[float]]]:
    """Parse any of the ``value (freq)`` spectral files. Returns [(time, freqs, values)] newest first."""
    out = []
    for ln in text.splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        tok = ln.split()
        try:
            t = datetime(int(tok[0]), int(tok[1]), int(tok[2]), int(tok[3]), int(tok[4]), tzinfo=timezone.utc)
        except (ValueError, IndexError):
            continue
        pairs = _PAIR.findall(" ".join(tok[5:]))
        freqs = [float(f) for _, f in pairs]
        vals = [float(v) for v, _ in pairs]
        if freqs:
            out.append((t, freqs, vals))
    return out


async def stdmet(buoy: str) -> list[dict]:
    text = await fetch(f"{BASE}/{buoy}.txt", ttl=BUOY_TTL, as_json=False)
    return parse_stdmet(text)


async def directional_spectrum(buoy: str, max_records: int = 1) -> list[dict]:
    """Latest directional spectral records: S(f), alpha1, alpha2, r1, r2 aligned on frequency."""
    names = ["data_spec", "swdir", "swdir2", "swr1", "swr2"]
    texts = await asyncio.gather(
        *(fetch(f"{BASE}/{buoy}.{n}", ttl=BUOY_TTL, as_json=False) for n in names)
    )
    parsed = {n: {t: (f, v) for t, f, v in parse_spectral(txt)} for n, txt in zip(names, texts)}
    common = sorted(set.intersection(*(set(p) for p in parsed.values())), reverse=True)
    records = []
    for t in common[:max_records]:
        freqs, spec = parsed["data_spec"][t]
        cols = {n: parsed[n][t][1] for n in names[1:]}
        if any(len(c) != len(freqs) for c in cols.values()):
            continue
        records.append({
            "time": t,
            "freq": freqs,
            "S": spec,
            "alpha1": cols["swdir"],
            "alpha2": cols["swdir2"],
            "r1": cols["swr1"],
            "r2": cols["swr2"],
        })
    return records


def hourly_hs(obs: list[dict]) -> dict[datetime, float]:
    """Average buoy Hs into top-of-hour bins (NDBC samples at :26/:56 or :00/:30)."""
    bins: dict[datetime, list[float]] = {}
    for o in obs:
        if o["hs"] is None:
            continue
        t = o["time"]
        key = t.replace(minute=0, second=0, microsecond=0)
        if t.minute >= 30:
            key += timedelta(hours=1)
        bins.setdefault(key, []).append(o["hs"])
    return {k: math.fsum(v) / len(v) for k, v in bins.items()}
