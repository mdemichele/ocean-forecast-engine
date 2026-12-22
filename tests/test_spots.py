"""Catch mistakes in app/spots.json, the file that is edited by hand most often."""
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import app

SPOTS = json.loads((Path(app.__file__).parent / "spots.json").read_text())["spots"]


def test_ids_are_unique():
    ids = [s["id"] for s in SPOTS]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("spot", SPOTS, ids=lambda s: s["id"])
def test_spot_is_well_formed(spot):
    assert spot["name"] and spot["island"] and spot["region"] and spot["break_type"]
    for lat, lon in (("lat", "lon"), ("model_lat", "model_lon")):
        assert -90 <= spot[lat] <= 90 and -180 <= spot[lon] <= 180
    # The model point is offshore of the break, not somewhere else entirely.
    assert abs(spot["lat"] - spot["model_lat"]) < 0.5 and abs(spot["lon"] - spot["model_lon"]) < 0.5
    for bearing in (spot["facing"], spot["offshore_wind"], *spot["window"]):
        assert 0 <= bearing <= 360
    assert len(spot["window"]) == 2
    low, high = spot["ideal_face_ft"]
    assert 0 < low < high
    assert 0 < spot["gain"] < 3
    assert spot["tide_pref"] in {"any", "low", "mid", "high"}
    assert "buoy" in spot and "tide_station" in spot
    ZoneInfo(spot["tz"])
