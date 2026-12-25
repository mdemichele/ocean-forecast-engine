"""Active National Weather Service alerts that matter to divers around Maui (free, keyless)."""
from __future__ import annotations

from datetime import datetime, timezone

from .http import fetch

URL = "https://api.weather.gov/alerts/active"
ALERT_TTL = 10 * 60

# Part of the event name: covers advisories, watches and warnings alike.
EVENTS = ("Surf", "Small Craft", "Gale", "Storm", "Hurricane", "Tsunami", "Flood", "Marine", "Rip Current", "Beach")
# Forecast zones on Maui, plus the marine zones ("Maui County Leeward Waters") and the channels beside it.
AREAS = ("Maui", "Haleakala", "Kahoolawe", "Maalaea", "Pailolo", "Alenuihaha")


def _parse(data: dict, now: datetime) -> list[dict]:
    out = {}
    for f in data.get("features", []):
        p = f.get("properties", {})
        event, area = p.get("event") or "", p.get("areaDesc") or ""
        ends = p.get("ends") or p.get("expires")
        if not any(e in event for e in EVENTS) or not any(a in area for a in AREAS):
            continue
        if ends and datetime.fromisoformat(ends) <= now:
            continue
        out[event, ends] = {"event": event, "headline": p.get("headline") or event, "ends": ends, "area": area}
    return list(out.values())


async def maui_alerts() -> list[dict]:
    data = await fetch(URL, {"area": "HI"}, ttl=ALERT_TTL, as_json=True)
    # Marine zones are listed under their own code, not the state's.
    sea = await fetch(URL, {"area": "PH"}, ttl=ALERT_TTL, as_json=True)
    both = {"features": data.get("features", []) + sea.get("features", [])}
    return _parse(both, datetime.now(timezone.utc))
