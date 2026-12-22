"""Forecast archive: snapshot every spot's forecast plus what the buoys saw.

Surfline's edge is not a secret physics model; it is decades of forecasts paired with
what actually happened. This module starts building that record for our own spots.

Each run writes one gzipped JSON file per spot:

    data/archive/YYYY/MM/DD/HHZ/<spot_id>.json.gz

holding the issue time, the hourly forecast (ensemble Hs, partitions, surf heights,
wind), each wave model's raw Hs, and the buoy's recent hourly history and latest
spectral partitions. Buoy history overlaps between runs, so later runs supply the
observations that verify earlier forecasts (see ``app.verify``).

Usage::

    python -m app.archive                 # all spots
    python -m app.archive pipeline hookipa
    python -m app.archive --out /tmp/arc
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from .engine import forecast
from .sources import http

ROOT = Path(__file__).resolve().parent.parent
SPOTS = json.loads((Path(__file__).parent / "spots.json").read_text())["spots"]
DEFAULT_OUT = ROOT / "data" / "archive"
SCHEMA = 1

log = logging.getLogger("archive")


def snapshot(fc: dict) -> dict:
    """Reduce a full forecast payload to what verification and training need."""
    buoy = fc.get("buoy")
    ver = fc.get("ensemble", {}).get("verification", {})
    return {
        "schema": SCHEMA,
        "spot_id": fc["spot"]["id"],
        "issued": fc["generated_at"],
        "model_grid": fc.get("model_grid"),
        "spot_params": {k: fc["spot"].get(k) for k in ("gain", "facing", "window", "buoy")},
        "hours": [
            {
                "time": h["time"],
                "hs_m": h["hs_m"],
                "hs_lo_m": h["hs_lo_m"],
                "hs_hi_m": h["hs_hi_m"],
                "face_ft": [h["surf"]["face_ft_min"], h["surf"]["face_ft_max"]],
                "swells": [[s["type"], s["hs_m"], s["tp_s"], s["dir"]] for s in h["swells"]],
                "wind": [h["wind"]["speed_kn"], h["wind"]["dir"]] if h.get("wind") else None,
                "rating": h["rating"]["score"],
            }
            for h in fc["hours"]
        ],
        "model_times": ver.get("times", []),
        "raw_models": fc.get("raw_models", {}),
        "model_stats": fc.get("ensemble", {}).get("stats", {}),
        "buoy": {
            "id": buoy["id"],
            "obs_hourly": ver.get("obs", {}),
            "latest": buoy["latest"],
            "partitions": buoy["partitions"],
            "spectrum_time": buoy["spectrum_time"],
        } if buoy else None,
    }


def write(snap: dict, out: Path) -> Path:
    issued = datetime.strptime(snap["issued"], "%Y-%m-%dT%H:%MZ")
    d = out / issued.strftime("%Y/%m/%d/%HZ")
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{snap['spot_id']}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(snap, f, separators=(",", ":"))
    return path


async def run(spot_ids: list[str] | None, out: Path) -> int:
    spots = [s for s in SPOTS if not spot_ids or s["id"] in spot_ids]
    failures = 0
    try:
        for spot in spots:  # sequential: be polite to the free upstream APIs
            try:
                fc = await forecast.spot_forecast(spot, include_raw=True)
                path = write(snapshot(fc), out)
                log.info("archived %s -> %s", spot["id"], path.relative_to(out))
            except Exception as exc:
                failures += 1
                log.warning("skipped %s: %r", spot["id"], exc)
    finally:
        await http.close()
    return failures


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("spots", nargs="*", help="spot ids (default: all)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    failures = asyncio.run(run(args.spots, args.out))
    # A partial archive is still useful; fail only if nothing was written.
    total = len(args.spots) if args.spots else len(SPOTS)
    raise SystemExit(1 if failures == total else 0)


if __name__ == "__main__":
    main()
