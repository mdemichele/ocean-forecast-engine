import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.engine import divemap
from app.engine.swellmap import PARTITIONS
from app.sources import coops, doh, nws, openmeteo

NOW = datetime(2026, 12, 22, 17, 20, tzinfo=timezone.utc)  # 7:20 am in Hawaii
N_WX = len(divemap.SITES) + len(divemap.RAIN_AREAS)


def _stamps(start, n):
    return [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]


def _sea(**parts):
    """Constant sea: swell_wave=(hs, tp, dir)."""
    n = 48
    h = {"time": _stamps(NOW.replace(hour=0, minute=0), n)}
    for var in PARTITIONS.values():
        for k, f in enumerate(("height", "period", "direction")):
            h[f"{var}_{f}"] = [parts[var][k] if var in parts else None] * n
    return {"hourly": h}


def _air(wind=5.0, rain=0.0):
    n = 24 * 5
    return {"hourly": {"time": _stamps(NOW.replace(hour=0, minute=0) - timedelta(days=3), n), "wind_speed_10m": [wind] * n,
                       "wind_direction_10m": [70.0] * n, "precipitation": [rain] * n}}


def _build(sea, air=None, tides=None):
    out = divemap.build([sea] * len(divemap.SITES), [air or _air()] * N_WX, tides or {}, [], NOW)
    return {s["id"]: s for s in out["sites"]}


def test_worst_factor_decides():
    assert divemap.rate(1.0, 5, 0.0)["rating"] == "good"
    assert divemap.rate(1.0, 14, 0.0)["rating"] == "fair"
    assert divemap.rate(6.0, 2, 0.0)["rating"] == "no_go"
    r = divemap.rate(4.0, 25, 0.0)
    assert r["rating"] == "no_go" and r["reasons"][0].startswith("Strong wind")
    brown = divemap.rate(0.5, 2, 2.0)
    assert brown["rating"] == "no_go" and brown["visibility"] == "murky"


def test_missing_data_never_reads_as_good():
    for wind, rain in ((None, 0.0), (5, None), (None, None)):
        r = divemap.rate(0.5, wind, rain)
        assert r["rating"] == "fair" and r["visibility"] is None
    assert divemap.rate(8.0, None, None)["rating"] == "no_go"


def test_north_swell_closes_honolua_but_not_the_south_side():
    sites = _build(_sea(swell_wave=(2.5, 15.0, 330)))
    assert sites["honolua-bay"]["hours"][0]["rating"] == "no_go"
    assert sites["makena"]["hours"][0]["rating"] == "good"
    assert sites["molokini"]["hours"][0]["rating"] == "good"  # Maui is in the way


def test_south_swell_does_the_reverse():
    sites = _build(_sea(swell_wave=(1.5, 16.0, 200)))
    assert sites["honolua-bay"]["hours"][0]["rating"] == "good"
    assert sites["olowalu"]["hours"][0]["rating"] == "no_go"


def test_hours_are_daylight_from_now_and_no_wave_data_is_not_calm():
    hours = _build(_sea(swell_wave=(0.3, 12.0, 330)))["ulua"]["hours"]
    local = [datetime.fromisoformat(h["time"]).astimezone(divemap.TZ).hour for h in hours]
    assert local[0] == 7 and min(local) >= 7 and max(local) <= 17
    assert _build(_sea())["ulua"]["hours"] == []


def test_rain_is_a_72_hour_total_and_skips_molokini():
    sites = _build(_sea(swell_wave=(0.3, 12.0, 330)), _air(rain=0.5))  # 36 mm in 72 h
    assert sites["olowalu"]["hours"][0]["rain_in"] == pytest.approx(36 / 25.4, abs=0.01)
    assert sites["olowalu"]["hours"][0]["rating"] == "no_go"
    assert sites["molokini"]["hours"][0]["rating"] == "good"


def test_low_tide_tightens_shallow_sites_only():
    assert divemap.rate(2.5, 5, 0.0)["rating"] == "good"
    assert divemap.rate(2.5, 5, 0.0, low_and_shallow=True)["rating"] == "fair"


def test_best_window_is_longest_then_earliest():
    def h(i, r):
        return {"time": f"2026-12-22T{17 + i:02d}:00Z", "rating": r}
    w = divemap.best_window([h(0, "good"), h(1, "fair"), h(2, "good"), h(3, "good"), h(4, "no_go")])
    assert (w["start"], w["end"]) == ("2026-12-22T19:00Z", "2026-12-22T21:00Z")
    assert divemap.best_window([h(0, "no_go")]) is None


def test_alerts_keep_maui_ocean_events_that_are_still_active():
    def f(event, area, ends):
        return {"properties": {"event": event, "areaDesc": area, "headline": event, "ends": ends, "expires": None}}
    later, past = "2026-12-23T18:00:00-10:00", "2026-12-21T18:00:00-10:00"
    got = nws._parse({"features": [
        f("High Surf Warning", "Oahu North Shore; Maui Windward West", later), f("High Surf Advisory", "Kauai North", later),
        f("Red Flag Warning", "Maui Leeward West", later), f("Flood Watch", "Windward Haleakala", past),
        f("Small Craft Advisory", "Maui County Leeward Waters", later)]}, NOW)
    assert [a["event"] for a in got] == ["High Surf Warning", "Small Craft Advisory"]


def test_map_survives_losing_everything_but_waves(monkeypatch):
    async def sea(points, days, past_days=0):
        now = datetime.now(timezone.utc)
        s = _sea(swell_wave=(0.3, 12.0, 330))
        s["hourly"]["time"] = _stamps(now.replace(hour=0, minute=0, second=0, microsecond=0), 48)
        return [s] * len(points)

    async def down(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(openmeteo, "marine_points", sea)
    for mod, name in ((openmeteo, "weather_points"), (coops, "predictions"), (nws, "maui_alerts"), (doh, "maui_advisories")):
        monkeypatch.setattr(mod, name, down)
    out = asyncio.run(divemap.maui())
    assert out["alerts"] is None and out["advisories"] is None  # "not checked", which differs from "none"
    assert {h["rating"] for s in out["sites"] for h in s["hours"]} == {"fair"}


def _site(name, **best):
    def w(rating, start, end):
        return {"rating": rating, "start": f"2026-12-22T{start}:00Z", "end": f"2026-12-22T{end}:00Z"}
    return {"id": name, "best": {d: w(*b) if b else None for d, b in best.items()}}


def test_outlook_takes_the_first_good_day_and_its_longest_window():
    o = divemap.outlook([_site("a", d1=("fair", 10, 20), d2=("good", 10, 12)), _site("b", d1=None, d2=("good", 10, 15)), _site("c", d3=("good", 10, 20))])
    assert (o["date"], o["site"], o["rating"], o["sites"], o["first_day"]) == ("d2", "b", "good", ["a", "b"], False)


def test_outlook_falls_back_to_fair_then_to_nothing():
    o = divemap.outlook([_site("a", d1=None, d2=("fair", 10, 12))])
    assert (o["date"], o["rating"]) == ("d2", "fair")
    assert divemap.outlook([_site("a", d1=None), _site("b", d1=None)]) is None
    assert divemap.outlook([_site("a")]) is None


def test_outlook_never_points_at_a_closed_site():
    sites = divemap.build([_sea(swell_wave=(2.5, 15.0, 330))] * len(divemap.SITES), [_air()] * N_WX, {}, [], NOW)
    assert sites["outlook"]["rating"] == "good" and "honolua-bay" not in sites["outlook"]["sites"]
