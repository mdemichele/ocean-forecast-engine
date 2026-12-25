#!/usr/bin/env python3
"""Rebuild app/reef_water.json from a Hui O Ka Wai Ola quarterly export. No network, standard library only.

    python scripts/build_reef_water.py path/to/2026-3rd-quarter.0.tsv

The export comes out about every three months in reports/web-export-quarterly-reports/ at
https://github.com/brathfon/hui-reports, and as a spreadsheet at https://doi.org/10.5281/zenodo.1173717.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "reef_water.json"

MEASURES = {
    "murkiness": {"column": "Turbidity", "digits": 1},
    "nitrate": {"column": "NNN", "digits": 0},
    "phosphorus": {"column": "TotalP", "digits": 1},
}
MAUI = ("WM", "SM")     # compare with Maui beaches only, not Lanai or Molokai
RECENT_YEARS = 3
MIN_RECENT = 12         # samples in the recent window before a beach is compared
MIN_YEAR = 6            # samples in a year before it gets a yearly value
MIN_TREND_YEARS = 6
TREND_Z = 2.576         # p < 0.01. Strict, because nearby samples aren't independent
P_TO_N = 30.973762 / 14.0067


def number(text: str) -> float | None:
    try:
        v = float(text)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def phosphorus_copied_from_nitrogen(row: dict) -> bool:
    """One lab batch (West Maui, April 23-26, 2024) reports phosphorus as nitrogen times the ratio of
    their atomic weights, up to 20 times the usual level. No other sample comes this close to that ratio."""
    n, p = number(row["TotalN"]), number(row["TotalP"])
    return bool(n and p) and abs(p / n - P_TO_N) < 0.0006


def read(path: Path) -> tuple[list[dict], int]:
    samples, dropped = [], 0
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            if row["Region"] not in MAUI:
                continue
            values = {k: number(row[m["column"]]) for k, m in MEASURES.items()}
            if phosphorus_copied_from_nitrogen(row):
                values["phosphorus"] = None
                dropped += 1
            samples.append({"station": row["Station"], "beach": row["SiteName"], "lat": float(row["Lat"]), "lon": float(row["Long"]),
                            "date": datetime.strptime(row["Date"], "%m/%d/%y").date(), **values})
    return samples, dropped


def trend(points: list[tuple[date, float]]) -> str | None:
    """Seasonal Kendall test on quarterly medians: each quarter is compared only with the same quarter
    in other years, so wet and dry seasons don't look like a trend. None means too few years."""
    quarters = defaultdict(list)
    for d, v in points:
        quarters[(d.month - 1) // 3, d.year].append(v)
    if len({y for _, y in quarters}) < MIN_TREND_YEARS:
        return None
    s = var = 0.0
    for q in range(4):
        x = [median(quarters[k]) for k in sorted(quarters) if k[0] == q]
        n = len(x)
        s += sum((b > a) - (b < a) for i, a in enumerate(x) for b in x[i + 1:])
        var += (n * (n - 1) * (2 * n + 5) - sum(t * (t - 1) * (2 * t + 5) for t in (x.count(v) for v in set(x)))) / 18
    if not var or abs(s) < 1:
        return "none"
    z = (abs(s) - 1) / math.sqrt(var)
    return "none" if z < TREND_Z else "rising" if s > 0 else "falling"


def level(value: float, others: list[float]) -> str:
    """Which third of the sampled beaches this one falls in. Ties count half."""
    rank = sum((o < value) + 0.5 * (o == value) for o in others) / len(others)
    return "low" if rank < 1 / 3 else "high" if rank > 2 / 3 else "typical"


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    return 111.2 * math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0])))


def build(samples: list[dict], dropped: int, dive_sites: list[dict], release: str) -> dict:
    by_station = defaultdict(list)
    for s in samples:
        by_station[s["station"]].append(s)
    last = max(s["date"] for s in samples)
    since = date(last.year - RECENT_YEARS, last.month, min(last.day, 28))

    recent = {k: {} for k in MEASURES}
    for code, rows in by_station.items():
        for k in MEASURES:
            v = [r[k] for r in rows if r["date"] > since and r[k] is not None]
            if len(v) >= MIN_RECENT:
                recent[k][code] = median(v)

    sites = {}
    for site in dive_sites:
        code = site.get("water_station")
        if not code:
            continue
        rows = by_station[code]
        measures = {}
        for k, m in MEASURES.items():
            points = [(r["date"], r[k]) for r in rows if r[k] is not None]
            years = defaultdict(list)
            for d, v in points:
                years[d.year].append(v)
            value = recent[k].get(code)
            measures[k] = {
                "value": None if value is None else round(value, m["digits"]),
                "level": None if value is None else level(value, list(recent[k].values())),
                "trend": trend(points),
                "years": {str(y): round(median(v), m["digits"]) for y, v in sorted(years.items()) if len(v) >= MIN_YEAR},
            }
        sites[site["id"]] = {
            "beach": rows[0]["beach"], "km": round(km((site["lat"], site["lon"]), (rows[0]["lat"], rows[0]["lon"])), 1),
            "samples": len(rows), "first": min(r["date"] for r in rows).isoformat(), "last": max(r["date"] for r in rows).isoformat(),
            "measures": measures,
        }
    return {"release": release, "since": since.isoformat(), "last": last.isoformat(),
            "beaches_compared": min(len(v) for v in recent.values()), "phosphorus_results_left_out": dropped, "sites": sites}


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    path = Path(sys.argv[1])
    dive_sites = json.loads((ROOT / "app" / "dive_sites.json").read_text())["sites"]
    out = build(*read(path), dive_sites, path.stem)
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: {len(out['sites'])} sites, {out['beaches_compared']} beaches compared, samples to {out['last']}, "
          f"{out['phosphorus_results_left_out']} phosphorus results left out")


if __name__ == "__main__":
    main()
