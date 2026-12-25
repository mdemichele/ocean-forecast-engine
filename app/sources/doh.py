"""Open water advisories from the Hawaii Department of Health's Clean Water Branch (free, keyless).

This is the JSON feed behind the department's own map at https://eha-cloud.doh.hawaii.gov/cwb/. It has no
published documentation, so the parser is strict: a changed format raises, which callers report as
"couldn't check". It must never look like "no advisories".
"""
from __future__ import annotations

import math
import re

from .http import fetch

URL = "https://eha-cloud.doh.hawaii.gov/cwb/api/events"
TTL = 10 * 60
Shape = list[list[tuple[float, float]]]  # rings or single points, as (lon, lat)


def parse_wkt(text: str | None) -> Shape | None:
    """Rings of a POLYGON or MULTIPOLYGON, or a POINT as one single-point ring. None if anything looks off."""
    m = re.fullmatch(r"\s*(POINT|POLYGON|MULTIPOLYGON)\s*(\(.*\))\s*", text or "", re.S)
    if not m:
        return None
    shape = []
    for ring in re.findall(r"\(([^()]+)\)", m[2]):
        try:
            points = [tuple(float(v) for v in pair.split()) for pair in ring.split(",")]
        except ValueError:
            return None
        if any(len(p) != 2 or not (-180 <= p[0] <= 180 and -90 <= p[1] <= 90) for p in points):
            return None
        if m[1] != "POINT" and len(points) < 4:
            return None
        shape.append(points)
    return shape or None


def distance_km(shape: Shape, lat: float, lon: float) -> float:
    """0 inside the shape, otherwise the distance to its nearest edge."""
    kx, ky = 111.32 * math.cos(math.radians(lat)), 110.6
    best, inside = math.inf, False
    for ring in shape:
        pts = [((x - lon) * kx, (y - lat) * ky) for x, y in ring]
        for (ax, ay), (bx, by) in zip(pts, pts[1:] or pts):
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy
            t = min(1.0, max(0.0, -(ax * dx + ay * dy) / length)) if length else 0.0
            best = min(best, math.hypot(ax + t * dx, ay + t * dy))
            if (ay > 0) != (by > 0) and ax - ay * dx / dy > 0:
                inside = not inside
    return 0.0 if inside else best


def parse(data: dict) -> list[dict]:
    """Open advisories that could apply to Maui. ``scope`` is "all", "area" or "unknown" (can't be placed)."""
    events = data["list"]
    if len(events) < data.get("totalResultsCount", len(events)):
        raise ValueError(f"feed returned {len(events)} of {data['totalResultsCount']} advisories")
    out = []
    for e in events:
        # Go by `type`. `hasBwa` is false on actual brown water advisories.
        kind, title, status = e["type"], e["title"], e["status"]
        statewide = bool(e.get("isStatewide"))
        island = (e.get("island") or {}).get("cleanName")
        if status != "Open" or not (statewide or island in ("Maui", None)):
            continue
        shapes = [parse_wkt(loc.get("geometry")) for loc in e.get("locations") or []]
        if statewide or (e.get("isIslandWide") and island == "Maui"):
            scope = "all"
        else:
            scope = "area" if shapes and all(shapes) else "unknown"
        out.append({"id": e["id"], "type": kind, "title": title, "posted": e.get("postedDateHst"), "scope": scope,
                    "shape": [ring for s in shapes if s for ring in s],
                    "url": f"https://eha-cloud.doh.hawaii.gov/cwb/#!/event/{int(e['id'])}/details/view"})
    return out


async def maui_advisories() -> list[dict]:
    return parse(await fetch(URL, {"expand": "locations", "status": "Open"}, ttl=TTL, as_json=True))
