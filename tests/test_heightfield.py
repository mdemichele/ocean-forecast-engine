import sys

import pytest
from fastapi.testclient import TestClient

from app import main
from app.engine import heightfield, swellmap
from tests.test_swellmap import NOW, _loc

LAHAINA_CHANNEL = (20.87, -156.76)


def _swell_map(hs):
    return {"points": [{"lat": a, "lon": b} for a, b in swellmap.POINTS],
            "frames": [{"time": "2026-12-22T03:00Z", "hs_m": [hs(a, b) for a, b in swellmap.POINTS]}]}


def _inside(ring, lat, lon):
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def _band_at(bands, lat, lon):
    for b in bands:
        g = b["geometry"]
        for poly in g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]:
            if _inside(poly[0], lat, lon) and not any(_inside(h, lat, lon) for h in poly[1:]):
                return b["band"]
    return None


def test_total_height_adds_partitions_in_energy_and_keeps_gaps():
    locs = [_loc(21, -156 - i / 10, {"swell_wave": (1.2, 14.0, 320), "wind_wave": (0.9, 7.0, 70)}) for i in range(3)]
    out = swellmap.build(locs + [_loc(20, -156, {})], NOW)
    assert out["frames"][0]["hs_m"] == [1.5, 1.5, 1.5, None]


def test_shading_puts_the_big_waves_on_the_right_side():
    pytest.importorskip("rustgis")
    # 3 m (9.8 ft) in the north, 0.9 m (3 ft) in the south.
    out = heightfield.build(_swell_map(lambda lat, lon: 3.0 if lat > 20.9 else 0.9))
    bands = out["frames"][0]["bands"]
    assert _band_at(bands, 21.44, -156.5) == 4
    assert _band_at(bands, 20.2, -156.5) == 1
    assert _band_at(bands, *LAHAINA_CHANNEL) is None  # no model point near enough


def test_flat_sea_is_one_band_and_missing_points_are_skipped():
    pytest.importorskip("rustgis")
    out = heightfield.build(_swell_map(lambda lat, lon: None if lon < -157.4 else 1.5))
    assert {b["band"] for b in out["frames"][0]["bands"]} == {2}
    assert heightfield.build(_swell_map(lambda *_: None))["frames"][0]["bands"] == []


def test_map_survives_without_rustgis(monkeypatch):
    async def fake():
        return _swell_map(lambda *_: 1.5)
    monkeypatch.setattr(swellmap, "maui", fake)
    monkeypatch.setitem(sys.modules, "rustgis", None)  # makes `import rustgis` fail
    client = TestClient(main.app)
    assert client.get("/api/swell-map").status_code == 200
    assert client.get("/api/swell-map/heights").status_code == 501
