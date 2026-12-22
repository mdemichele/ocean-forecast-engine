"""End-to-end check against a sea whose answer is known, with every upstream faked.

The buoy reads a steady 2.0 m. One wave model agrees and another runs 20% high. A working
engine lands near 2.0 m, keeps the swell's period and direction, and carries on through
the archive and the widget feed.
"""
import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import archive, verify, widget
from app.engine import forecast
from app.sources import coops, ndbc, openmeteo

TRUE_HS, PERIOD, DIRECTION = 2.0, 14.0, 320.0


def _hourly(params):
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    n = 24 * (params.get("past_days", 0) + params["forecast_days"])
    first = start - timedelta(days=params.get("past_days", 0))
    return [(first + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(n)]


def _marine(params):
    t = _hourly(params)
    if "models" not in params:
        return {"hourly": {"time": t, "sea_surface_temperature": [25.0] * len(t)}}
    out = {"time": t}
    for model, hs in (("ncep_gfswave016", TRUE_HS), ("ecmwf_wam", TRUE_HS * 1.2)):
        for var, value in (("wave_height", hs), ("wave_period", 12.0), ("swell_wave_height", hs),
                           ("swell_wave_period", PERIOD), ("swell_wave_direction", DIRECTION)):
            out[f"{var}_{model}"] = [value] * len(t)
    return {"latitude": 21.7, "longitude": -158.1, "hourly": out}


def _wind(params):
    t = _hourly(params)
    return {"hourly": {"time": t, "wind_speed_10m_gfs_seamless": [8.0] * len(t),
                       "wind_direction_10m_gfs_seamless": [135.0] * len(t),
                       "wind_gusts_10m_gfs_seamless": [10.0] * len(t)}}


def _tides():
    now = datetime.now(timezone.utc)
    return {"predictions": [
        {"t": (now + timedelta(hours=6 * i)).strftime("%Y-%m-%d %H:%M"), "v": str(i % 2), "type": "LH"[i % 2]}
        for i in range(-4, 72)]}


def _buoy():
    now = datetime.now(timezone.utc).replace(minute=0)
    rows = [f"{now - timedelta(hours=h):%Y %m %d %H %M} {TRUE_HS} {PERIOD:.0f} 9.0 {DIRECTION:.0f} 25.0"
            for h in range(72)]
    return "\n".join(["#YY MM DD hh mm WVHT DPD APD MWD WTMP", "#yr mo dy hr mn m sec sec degT degC", *rows])


@pytest.fixture
def known_sea(monkeypatch):
    down = set()  # add an upstream's name to take it offline

    async def fetch(url, params=None, **_):
        name = ("marine" if url == openmeteo.MARINE_URL else "wind" if url == openmeteo.WEATHER_URL
                else "tides" if url == coops.URL else "buoy")
        if name in down:
            raise httpx.ConnectError("offline")
        if name == "buoy" and not url.endswith(".txt"):
            return ""  # no directional spectrum
        return {"marine": lambda: _marine(params), "wind": lambda: _wind(params),
                "tides": _tides, "buoy": _buoy}[name]()

    for module in (openmeteo, ndbc, coops):
        monkeypatch.setattr(module, "fetch", fetch)
    return down


def _run(spot="pipeline"):
    return asyncio.run(forecast.spot_forecast(widget.SPOTS[spot], include_raw=True))


def test_engine_recovers_the_known_sea(known_sea):
    fc = _run()
    h = fc["hours"][0]
    assert h["hs_m"] == pytest.approx(TRUE_HS, rel=0.05)
    # Three days out the live-buoy nudge has faded, so this tests the bias and the weights.
    assert fc["hours"][72]["hs_m"] == pytest.approx(TRUE_HS, rel=0.05)
    assert (h["swells"][0]["tp_s"], h["swells"][0]["dir"]) == (PERIOD, DIRECTION)
    assert h["wind"]["relation"] == "offshore"
    assert h["tide"] is not None
    assert fc["ensemble"]["stats"]["ecmwf_wam"]["bias_ratio"] < 0.9  # the high model is pulled down
    assert len(fc["days"]) >= 15


@pytest.mark.parametrize("name", ["wind", "tides", "buoy"])
def test_losing_one_optional_source_still_gives_a_forecast(known_sea, name):
    known_sea.add(name)
    fc = _run()
    assert fc["hours"]
    widget.feed(fc)
    archive.snapshot(fc)


def test_losing_the_wave_models_is_an_error(known_sea):
    known_sea.add("marine")
    with pytest.raises(httpx.ConnectError):
        _run()


def test_archive_run_writes_files_that_verify_can_score(known_sea, tmp_path):
    assert asyncio.run(archive.run(["pipeline", "hookipa"], tmp_path)) == 0
    snaps = verify.load(tmp_path)
    assert {s["spot_id"] for s in snaps} == {"pipeline", "hookipa"}
    assert all(s["hours"] and s["raw_models"] for s in snaps)
