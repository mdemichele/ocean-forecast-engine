import asyncio
import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from app.engine import divemap
from app.sources import doh, http
from tests.test_divemap import NOW, N_WX, _air, _sea

# Three of the 13 advisories open on October 17, 2026, with staff names removed.
REAL = json.loads((Path(__file__).parent / "data" / "doh_events_20261017.json").read_text(encoding="utf-8"))
LAHAINA_TO_OLOWALU = "POLYGON ((-156.69 20.88, -156.61 20.80, -156.60 20.81, -156.68 20.89, -156.69 20.88))"


def _event(wkt=LAHAINA_TO_OLOWALU, island="Maui", **over):
    return {"id": 1, "type": "Brown Water Advisory", "title": "Brown Water Advisory at Olowalu, Maui", "status": "Open", "isStatewide": False,
            "isIslandWide": False, "hasBwa": False, "postedDateHst": "12-21-2026", "island": {"cleanName": island},
            "locations": [{"geometry": wkt}] if wkt else [], **over}


def _feed(*events):
    return doh.parse({"list": list(events), "totalResultsCount": len(events)})


def _sites(advisories):
    sea = _sea(swell_wave=(0.3, 12.0, 90))
    out = divemap.build([sea] * len(divemap.SITES), [_air()] * N_WX, {}, [], NOW, advisories)
    return {s["id"]: s for s in out["sites"]}


def _day(site, days):
    date = (NOW.astimezone(divemap.TZ) + timedelta(days=days)).date().isoformat()
    return {h["rating"] for h in site["hours"] if h["date"] == date}


def test_real_feed_parses_and_other_islands_are_left_out():
    assert doh.parse(REAL) == []
    waimea = next(e for e in REAL["list"] if e["id"] == 2172)
    assert doh.distance_km(doh.parse_wkt(waimea["locations"][0]["geometry"]), 21.6400, -158.0640) < 0.5
    as_maui = {**waimea, "island": {"cleanName": "Maui"}}
    assert [a["scope"] for a in _feed(as_maui)] == ["area"]  # hasBwa is false on this real advisory


def test_advisory_closes_the_sites_it_covers_today_and_caps_later_days():
    sites = _sites(_feed(_event()))
    assert _day(sites["olowalu"], 0) == {"no_go"} and _day(sites["olowalu"], 1) == {"fair"}
    assert sites["olowalu"]["hours"][0]["reasons"][0].startswith("State water advisory")
    assert {h["visibility"] for h in sites["olowalu"]["hours"]} == {"murky", None}
    assert sites["olowalu"]["best"][sites["olowalu"]["hours"][0]["date"]] is None
    assert _day(sites["makena"], 0) == {"good"} and sites["makena"]["advisories"] == []


@pytest.mark.parametrize("event", [_event(None, isIslandWide=True), _event(None, island=None, isStatewide=True)])
def test_wide_advisories_cover_every_shoreline_site_but_only_note_molokini(event):
    sites = _sites(_feed(event))
    assert all(_day(s, 0) == {"no_go"} for k, s in sites.items() if k != "molokini")
    assert _day(sites["molokini"], 0) == {"good"} and sites["molokini"]["advisories"][0]["rated"] is False


@pytest.mark.parametrize("wkt", [None, "", "POLYGON ((1 2, x y))", "CURVE (1 2)", "POLYGON ((-156.6 20.8, -156.5 20.8))"])
def test_an_advisory_that_cannot_be_placed_still_counts(wkt):
    sites = _sites(_feed(_event(wkt)))
    assert _day(sites["makena"], 0) == {"fair"} and _day(sites["olowalu"], 0) == {"fair"}


def test_the_outlook_skips_sites_and_days_closed_by_an_advisory():
    sea = [_sea(swell_wave=(0.3, 12.0, 90))] * len(divemap.SITES)
    one = divemap.build(sea, [_air()] * N_WX, {}, [], NOW, _feed(_event()))["outlook"]
    assert one["rating"] == "good" and "olowalu" not in one["sites"]
    wide = divemap.build(sea, [_air()] * N_WX, {}, [], NOW, _feed(_event(None, isIslandWide=True)))["outlook"]
    assert wide["sites"] == ["molokini"]


def test_an_advisory_never_improves_a_rating():
    hour = {"date": "2026-12-23", "rating": "no_go", "reasons": ["Heavy surf"]}
    warned = divemap.site_advisories(divemap.SITES[0], _feed(_event(None, isIslandWide=True)))
    after = divemap.apply_advisories(hour, warned, "2026-12-22")
    assert after["rating"] == "no_go" and after["reasons"][0] == "Heavy surf" and len(after["reasons"]) == 2


@pytest.mark.parametrize("bad", [{}, {"list": [{"id": 1}]}, {"list": [], "totalResultsCount": 4}])
def test_a_changed_or_partial_feed_is_an_error_not_an_all_clear(bad):
    with pytest.raises((KeyError, ValueError)):
        doh.parse(bad)


def test_unchecked_and_none_open_are_different():
    sea = [_sea(swell_wave=(0.3, 12.0, 90))] * len(divemap.SITES)
    assert divemap.build(sea, [_air()] * N_WX, {}, [], NOW, None)["advisories"] is None
    assert divemap.build(sea, [_air()] * N_WX, {}, [], NOW, [])["advisories"] == []


def test_the_feed_is_asked_for_json(monkeypatch):
    """The state's server sends a web page unless the request says it wants JSON."""
    def server(request):
        if request.headers["accept"] != "application/json":
            return httpx.Response(200, html="<!doctype html><title>GetEvents Snapshot</title>")
        return httpx.Response(200, json=REAL)

    async def get():
        async with httpx.AsyncClient(transport=httpx.MockTransport(server)) as client:
            monkeypatch.setattr(http, "_client", client)
            return await doh.maui_advisories()

    monkeypatch.setattr(http, "_cache", {})
    monkeypatch.setattr(http, "_locks", {})
    assert asyncio.run(get()) == []
