"""Verify archived forecasts against buoy observations, by lead time.

Answers "how good is our 1-day, 3-day, 10-day forecast, and which wave model is best
here?" using the files ``app.archive`` writes. Observations come from the buoy history
stored in every snapshot, so a forecast issued Monday is scored by the obs archived
later in the week.

Usage::

    python -m app.verify                     # summary across all spots
    python -m app.verify --spot pipeline
    python -m app.verify --json report.json
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .archive import DEFAULT_OUT

# Lead-time bins in hours: label -> [lo, hi)
LEAD_BINS = [
    ("0-24h", 0, 24),
    ("1-2d", 24, 48),
    ("2-3d", 48, 72),
    ("3-5d", 72, 120),
    ("5-7d", 120, 168),
    ("7-10d", 168, 240),
    ("10-16d", 240, 384),
]
ENSEMBLE = "ensemble"


def _t(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%MZ")


def load(archive: Path, spot: str | None = None) -> list[dict]:
    pattern = f"**/{spot}.json.gz" if spot else "**/*.json.gz"
    snaps = []
    for p in sorted(archive.glob(pattern)):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            snaps.append(json.load(f))
    return snaps


def observations(snaps: list[dict]) -> dict[str, dict[str, float]]:
    """buoy id -> {time: hs}. Later snapshots overwrite earlier ones (NDBC revises QC)."""
    obs: dict[str, dict[str, float]] = defaultdict(dict)
    for s in sorted(snaps, key=lambda s: s["issued"]):
        b = s.get("buoy")
        if b:
            obs[b["id"]].update({t: v for t, v in b["obs_hourly"].items() if v is not None})
    return obs


def _bin(lead_h: float) -> str | None:
    for label, lo, hi in LEAD_BINS:
        if lo <= lead_h < hi:
            return label
    return None


def pairs(snaps: list[dict]):
    """Yield (spot_id, source, lead_bin, forecast, observed) for every verifiable hour."""
    obs = observations(snaps)
    for s in snaps:
        b = s.get("buoy")
        if not b:
            continue
        ob = obs[b["id"]]
        issued = _t(s["issued"])
        for h in s["hours"]:
            o = ob.get(h["time"])
            if o is None or h["hs_m"] is None:
                continue
            lb = _bin((_t(h["time"]) - issued).total_seconds() / 3600)
            if lb:
                yield s["spot_id"], ENSEMBLE, lb, h["hs_m"], o
        for model, series in s.get("raw_models", {}).items():
            for t, f in zip(s["model_times"], series):
                o = ob.get(t)
                if o is None or f is None:
                    continue
                lb = _bin((_t(t) - issued).total_seconds() / 3600)
                if lb:
                    yield s["spot_id"], model, lb, f, o


def score(snaps: list[dict]) -> dict:
    """{source: {lead_bin: {n, bias_m, mae_m, rmse_m, ratio}}} over all spots."""
    acc: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for _, src, lb, f, o in pairs(snaps):
        acc[src][lb].append((f, o))
    out: dict[str, dict] = {}
    for src, bins in acc.items():
        out[src] = {}
        for label, _, _ in LEAD_BINS:
            xs = bins.get(label)
            if not xs:
                continue
            err = [f - o for f, o in xs]
            n = len(err)
            so = sum(o for _, o in xs)
            out[src][label] = {
                "n": n,
                "bias_m": round(sum(err) / n, 3),
                "mae_m": round(sum(abs(e) for e in err) / n, 3),
                "rmse_m": round(math.sqrt(sum(e * e for e in err) / n), 3),
                "ratio": round(sum(f for f, _ in xs) / so, 3) if so > 0 else None,
            }
    return out


def table(report: dict) -> str:
    labels = [b[0] for b in LEAD_BINS]
    srcs = sorted(report, key=lambda s: (s != ENSEMBLE, s))
    w = max([len(s) for s in srcs] + [8])
    lines = ["RMSE of significant wave height (m) vs buoy, by lead time. n = matched hours.", ""]
    lines.append(f"{'source':<{w}}  " + "  ".join(f"{lb:>12}" for lb in labels))
    for s in srcs:
        cells = []
        for lb in labels:
            c = report[s].get(lb)
            cells.append(f"{c['rmse_m']:.2f} (n={c['n']})".rjust(12) if c else " " * 11 + "-")
        lines.append(f"{s:<{w}}  " + "  ".join(cells))
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--archive", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--spot")
    ap.add_argument("--json", type=Path, help="also write the full report here")
    args = ap.parse_args()
    snaps = load(args.archive, args.spot)
    if not snaps:
        raise SystemExit(f"no snapshots under {args.archive}")
    report = score(snaps)
    print(f"{len(snaps)} snapshots\n")
    print(table(report) if report else "No forecast hours have a matching buoy observation yet.")
    if args.json:
        args.json.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
