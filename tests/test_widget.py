import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app import main, widget


def _fc():
    hour = {
        "time": "2026-12-22T05:00Z",
        "surf": {"face_ft_min": 4.04, "face_ft_max": 5.96},
        "rating": {"score": 6.04, "label": "Good"},
        "swells": [{"type": "swell_1", "hs_m": 1.5, "tp_s": 14.2, "dir": 318.0}] * 4,
        "wind": {"speed_kn": 11.6, "dir": 64.0, "relation": "cross-shore", "gust_kn": 15.0},
        "tide": {"ft": 1.2, "trend": "rising", "category": "mid"},
    }
    day = {"date": "2026-12-22", "face_ft_min": 3.0, "face_ft_max": 6.0,
           "best": {"time": "2026-12-22T17:00Z", "score": 7.0, "label": "Good"}}
    return {
        "spot": widget.SPOTS["hookipa"], "generated_at": "2026-12-22T05:33Z",
        "hours": [hour] * 90, "days": [day] * 16,
        "tides": [{"time": "2026-12-22T01:00Z", "ft": 0.1, "type": "L"},
                  {"time": "2026-12-22T09:00Z", "ft": 1.9, "type": "H"}],
        "ensemble": {"big": "x" * 1000},
    }


def test_feed_is_trimmed_and_small():
    f = widget.feed(_fc())
    assert (f["schema"], f["spot"]["id"]) == (1, "hookipa")
    assert (len(f["hours"]), len(f["days"])) == (48, 7)
    h = f["hours"][0]
    assert h["face_ft"] == [4.0, 6.0]
    assert h["swells"] == [{"ft": 4.9, "s": 14, "dir": 318}] * 3
    assert h["wind"] == {"kn": 12, "dir": 64, "relation": "cross-shore"}
    assert [t["type"] for t in f["tides"]] == ["H"]  # past tides are dropped
    assert len(json.dumps(f)) < 20_000


def test_feed_survives_missing_wind_and_tide():
    fc = _fc()
    fc["hours"] = [{**fc["hours"][0], "wind": None, "tide": None}]
    h = widget.feed(fc)["hours"][0]
    assert h["wind"] is None and h["tide_ft"] is None


@pytest.fixture
def upstream(monkeypatch):
    box = {"error": None}

    async def fake(spot):
        if box["error"]:
            raise box["error"]
        return _fc()

    monkeypatch.setattr(widget.forecast, "spot_forecast", fake)
    return box


def test_failed_run_keeps_the_previous_file(tmp_path, upstream):
    assert asyncio.run(widget.run(["hookipa"], tmp_path)) == 0
    before = (tmp_path / "hookipa.json").read_text()
    upstream["error"] = RuntimeError("down")
    assert asyncio.run(widget.run(["hookipa"], tmp_path)) == 1
    assert (tmp_path / "hookipa.json").read_text() == before


def test_endpoint(upstream):
    c = TestClient(main.app)
    assert c.get("/api/widget/hookipa").json()["spot"]["name"] == "Ho'okipa"
    assert c.get("/api/widget/nope").status_code == 404
    upstream["error"] = RuntimeError("down")
    assert c.get("/api/widget/hookipa").status_code == 502
