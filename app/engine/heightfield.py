"""Shaded wave-height bands for the Maui map, made with RustGIS.

The swell map knows wave height only at its model points. This fills the open water between
them: ordinary kriging to a grid, then contour polygons, both by the ``rustgis`` package.

RustGIS is optional (``requirements-map.txt``). Without it the map still works, unshaded.

The interpolation knows nothing about islands, so shading stops ``REACH_KM`` from the nearest
model point. That leaves the channels between Maui, Lanai and Kahoolawe blank on purpose.
"""
from __future__ import annotations

import json

from .swellmap import POINTS

FT = 3.28084
LEVELS_FT = [2, 4, 6, 9, 12]  # band edges: under 2, 2-4, ... 12 and up
REACH_KM = 26      # just over half the diagonal between model points, so open water has no gaps
CELL_DEG = 0.04
MIN_POINTS = 6     # too few points say nothing about the field
# Fixed variogram. Fitting one per frame would make the shading jump between time steps.
VARIOGRAM = {"model": "Spherical", "range": 3, "sill": 1, "nugget": 0, "fit": False}
EXTENT = "-157.72,19.90,-155.24,21.70"  # west, south, east, north


class Unavailable(RuntimeError):
    """RustGIS isn't installed."""


def _points_layer(session, name: str, points: list[dict], props: list[dict]):
    return session.add_geojson({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": pr,
         "geometry": {"type": "Point", "coordinates": [p["lon"], p["lat"]]}}
        for p, pr in zip(points, props)]}, name=name)


def _round(c):
    return round(c, 3) if isinstance(c, (int, float)) else [_round(x) for x in c]


def _bands(session, points: list[dict], hs_m: list, mask) -> list[dict]:
    """Contour polygons for one time: [{band, geometry}], band indexing the gaps in LEVELS_FT."""
    seen = [(p, h) for p, h in zip(points, hs_m) if h is not None]
    if len(seen) < MIN_POINTS:
        return []
    layer = _points_layer(session, "hs", [p for p, _ in seen], [{"ft": h * FT} for _, h in seen])
    out = session.run_tool("kriging", input=layer, field="ft", extent=EXTENT, pixelSize=CELL_DEG, **VARIOGRAM)
    grid = out[0] if isinstance(out, list) else out  # prediction, then variance
    contours = session.run_tool("contour", input=grid, levels=",".join(map(str, LEVELS_FT)),
                                outputType="Polygons", mask=mask)
    raw = contours.to_geojson()
    fc = json.loads(raw) if isinstance(raw, str) else raw
    bands = []
    for f in fc["features"]:
        # The outer bands end at the lowest and highest value, so use the middle to tell them apart.
        mid = (f["properties"]["ELEV_MIN"] + f["properties"]["ELEV_MAX"]) / 2
        g = f["geometry"]
        bands.append({"band": sum(mid >= x for x in LEVELS_FT),
                      "geometry": {"type": g["type"], "coordinates": _round(g["coordinates"])}})
    return bands


def build(swell_map: dict) -> dict:
    """Shading for every frame of ``swellmap.build``'s output. Slow enough to run in a thread."""
    try:
        import rustgis
    except ImportError as exc:
        raise Unavailable("height shading needs: pip install -r requirements-map.txt") from exc

    points = swell_map["points"]
    base = rustgis.Session()
    wanted = _points_layer(base, "model points", [{"lat": a, "lon": b} for a, b in POINTS], [{}] * len(POINTS))
    reach = base.run_tool("buffer", input=wanted, distance=REACH_KM, units="Kilometers", dissolve="All").to_geojson()
    reach = json.loads(reach) if isinstance(reach, str) else reach
    frames = []
    for f in swell_map["frames"]:
        s = rustgis.Session()  # a fresh one, so layers and undo history don't pile up
        frames.append({"time": f["time"], "bands": _bands(s, points, f["hs_m"], s.add_geojson(reach, name="reach"))})
    return {"levels_ft": LEVELS_FT, "frames": frames}
