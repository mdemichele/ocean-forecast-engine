"""Compact per-spot feed for a phone widget.

The full forecast payload is far too big for a widget, so this trims it to what fits on a
Home Screen: 48 hourly steps, a week of daily summaries and the coming tides. Heights are
in feet because that is how they are shown.

Serve it from the app (``GET /api/widget/{spot_id}``) or write static files that any
public host can serve::

    python -m app.widget hookipa --out /tmp/feed     # /tmp/feed/hookipa.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path

from .engine import forecast
from .sources import http

SPOTS = {s["id"]: s for s in json.loads((Path(__file__).parent / "spots.json").read_text())["spots"]}
SCHEMA = 1  # raise it when a field changes meaning or goes away: widgets update separately
HOURS = 48
DAYS = 7
SWELLS = 3
M_TO_FT = 3.28084

log = logging.getLogger("widget")


def _swell(p: dict) -> dict:
    return {"ft": round(p["hs_m"] * M_TO_FT, 1), "s": round(p["tp_s"]), "dir": round(p["dir"])}


def _face(x: dict) -> list[float]:
    return [round(x["face_ft_min"], 1), round(x["face_ft_max"], 1)]


def _rating(r: dict) -> dict:
    return {"label": r["label"], "score": round(r["score"], 1)}


def feed(fc: dict) -> dict:
    """Reduce a ``forecast.spot_forecast`` payload to the widget feed."""
    spot, start = fc["spot"], fc["generated_at"]
    return {
        "schema": SCHEMA,
        "spot": {"id": spot["id"], "name": spot["name"], "tz": spot["tz"], "facing": spot["facing"]},
        "generated_at": start,
        "hours": [
            {
                "time": h["time"],
                "face_ft": _face(h["surf"]),
                "rating": _rating(h["rating"]),
                "swells": [_swell(p) for p in h["swells"][:SWELLS]],  # biggest surf first
                "wind": {"kn": round(h["wind"]["speed_kn"]), "dir": round(h["wind"]["dir"]),
                         "relation": h["wind"]["relation"]} if h.get("wind") else None,
                "tide_ft": h["tide"]["ft"] if h.get("tide") else None,
            }
            for h in fc["hours"][:HOURS]
        ],
        "days": [
            {"date": d["date"], "face_ft": _face(d), "best": {"time": d["best"]["time"], **_rating(d["best"])}}
            for d in fc["days"][:DAYS]
        ],
        # ISO timestamps in one format, so they compare as text.
        "tides": [{"time": t["time"], "ft": t["ft"], "type": t["type"]}
                  for t in fc["tides"] if t["time"] >= start][:8],
    }


def write(payload: dict, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{payload['spot']['id']}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)  # never leave a half-written feed
    return path


async def run(spot_ids: list[str], out: Path) -> int:
    """Write each spot's feed. A failed spot keeps its previous file. Returns failures."""
    failures = 0
    try:
        for sid in spot_ids:
            try:
                payload = feed(await forecast.spot_forecast(SPOTS[sid]))
                if not payload["hours"]:
                    raise RuntimeError("forecast has no hours")
                log.info("wrote %s", write(payload, out))
            except Exception as exc:
                failures += 1
                log.warning("skipped %s: %r", sid, exc)
    finally:
        await http.close()
    return failures


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("spots", nargs="+", help="spot ids")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    unknown = [s for s in args.spots if s not in SPOTS]
    if unknown:
        ap.error(f"unknown spot(s): {', '.join(unknown)}")
    raise SystemExit(1 if asyncio.run(run(args.spots, args.out)) else 0)


if __name__ == "__main__":
    main()
