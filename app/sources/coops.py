"""NOAA CO-OPS tide predictions (harmonic high/low predictions, MLLW datum, feet)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .http import fetch

URL = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
TIDE_TTL = 6 * 3600


def _parse(preds: list[dict]) -> list[dict]:
    out = []
    for p in preds:
        t = datetime.strptime(p["t"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        rec = {"time": t, "ft": float(p["v"])}
        if "type" in p:
            rec["type"] = p["type"]
        out.append(rec)
    return out


async def predictions(station: str, start: datetime, days: int = 17) -> dict:
    begin = (start - timedelta(days=1)).strftime("%Y%m%d")
    end = (start + timedelta(days=days)).strftime("%Y%m%d")
    common = {
        "product": "predictions", "station": station, "datum": "MLLW", "units": "english",
        "time_zone": "gmt", "format": "json", "begin_date": begin, "end_date": end,
        "application": "ocean-forecast-engine",
    }
    # Only high/low predictions are requested: subordinate stations (most surf-adjacent
    # ones) don't support interval=h, and a cosine curve through the extrema is the
    # standard way to recover intermediate heights (engine/tide.py).
    hilo = await fetch(URL, {**common, "interval": "hilo"}, ttl=TIDE_TTL, as_json=True)
    return {"hilo": _parse(hilo.get("predictions", []))}
