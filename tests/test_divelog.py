import csv
import io
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import divelog
from app.engine import divemap
from app.main import app
from app.sources import coops, doh, nws, openmeteo
from tests.test_divemap import _air, _sea, _stamps

SAID = {"time": "2026-12-22T18:00Z", "rating": "good", "reasons": [], "visibility": "clear", "surf_ft": 1.0, "wind_kn": 5.0, "rain_in": 0.0, "tide_ft": 1.2}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DIVE_LOG_DB", str(tmp_path / "log.sqlite3"))

    async def said(site, when):
        return SAID
    monkeypatch.setattr(divemap, "snapshot", said)
    return TestClient(app)


def _report(**over):
    return {"id": str(uuid4()), "site": "molokini", "dived_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(), "call": "good",
            "visibility_ft": 80, "current": "mild", "surge": "none", "water_temp_f": 76, "notes": "Clear", **over}


def _code(name="Aloha Dive Co"):
    return {"X-Operator-Code": divelog.add_operator(name)}


def test_reading_is_open_but_writing_needs_an_active_code(client):
    code = _code()
    assert client.get("/api/dive-log").json()["reports"] == []
    assert client.post("/api/dive-log", json=_report()).status_code == 401
    assert client.post("/api/dive-log", json=_report(), headers={"X-Operator-Code": "NOPE"}).status_code == 401
    assert client.get("/api/dive-log/me", headers={"X-Operator-Code": code["X-Operator-Code"].lower()}).json() == {"operator": "Aloha Dive Co"}
    assert client.post("/api/dive-log", json=_report(), headers=code).status_code == 201
    divelog.revoke("aloha dive co")
    assert client.post("/api/dive-log", json=_report(), headers=code).status_code == 401
    assert len(client.get("/api/dive-log").json()["reports"]) == 1


def test_codes_are_not_stored_or_returned(client, tmp_path):
    code = _code()
    client.post("/api/dive-log", json=_report(), headers=code)
    secret = code["X-Operator-Code"]
    assert secret.encode() not in (tmp_path / "log.sqlite3").read_bytes()
    assert secret not in client.get("/api/dive-log").text


def test_resending_saves_one_copy_and_ids_cannot_be_taken_over(client):
    a, b, r = _code("A"), _code("B"), _report()
    assert client.post("/api/dive-log", json=r, headers=a).status_code == 201
    assert client.post("/api/dive-log", json={**r, "notes": "again"}, headers=a).json()["notes"] == "Clear"
    assert client.post("/api/dive-log", json=r, headers=b).status_code == 409
    assert len(divelog.reports()) == 1


def test_operators_delete_only_their_own(client):
    a, b, r = _code("A"), _code("B"), _report()
    client.post("/api/dive-log", json=r, headers=a)
    assert client.delete(f"/api/dive-log/{r['id']}").status_code == 401
    assert client.delete(f"/api/dive-log/{r['id']}", headers=b).status_code == 404
    assert client.delete(f"/api/dive-log/{r['id']}", headers=a).status_code == 204
    assert divelog.reports() == []


@pytest.mark.parametrize("bad", [
    {"site": "atlantis"}, {"call": "great"}, {"visibility_ft": -1}, {"visibility_ft": 500}, {"water_temp_f": 20}, {"notes": "x" * 501}, {"extra": 1},
    {"dived_at": "2026-12-25T08:00:00"}, {"dived_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
    {"dived_at": (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()}])
def test_bad_reports_are_refused(client, bad):
    assert client.post("/api/dive-log", json=_report(**bad), headers=_code()).status_code == 422
    assert divelog.reports() == []


def test_a_report_is_saved_even_when_the_forecast_is_down(client, monkeypatch):
    async def down(*a):
        raise RuntimeError("down")
    monkeypatch.setattr(divemap, "snapshot", down)
    assert client.post("/api/dive-log", json=_report(), headers=_code()).json()["app"] is None
    assert divelog.score()["compared"] == 0


def test_score_counts_optimistic_and_cautious_misses(client):
    code = _code()
    for call in ("good", "fair", "no_go"):
        client.post("/api/dive-log", json=_report(call=call), headers=code)
    s = client.get("/api/dive-log").json()["score"]
    assert (s["compared"], s["matched"], s["too_optimistic"], s["too_cautious"]) == (3, 1, 2, 0)


def test_csv_cells_cannot_run_as_formulas(client):
    client.post("/api/dive-log", json=_report(notes='=HYPERLINK("http://x")'), headers=_code("@boat"))
    row = list(csv.DictReader(io.StringIO(client.get("/api/dive-log.csv").text)))[0]
    assert row["notes"].startswith("'=") and row["operator"] == "'@boat" and row["app_rating"] == "good"


def _fake_sources(monkeypatch):
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    async def sea(points, days, past_days=0):
        s = _sea(swell_wave=(0.3, 12.0, 330))
        s["hourly"]["time"] = _stamps(today - timedelta(days=past_days), 48)
        return [s] * len(points)

    async def air(points, past_days, days):
        a = _air()
        a["hourly"]["time"] = _stamps(today - timedelta(days=past_days), 120)
        return [a] * len(points)

    async def nothing(*a):
        return []
    monkeypatch.setattr(openmeteo, "marine_points", sea)
    monkeypatch.setattr(openmeteo, "weather_points", air)
    monkeypatch.setattr(nws, "maui_alerts", nothing)
    monkeypatch.setattr(doh, "maui_advisories", nothing)
    monkeypatch.setattr(coops, "predictions", nothing)


async def _snap(when):
    return await divemap.snapshot("ulua", when)


def test_snapshot_covers_a_dive_from_this_morning_or_yesterday(monkeypatch):
    import asyncio
    _fake_sources(monkeypatch)
    now = datetime.now(timezone.utc)
    # The most recent 9 am in Hawaii is always within the last 24 hours, whatever time this test runs.
    nine = now.astimezone(divemap.TZ).replace(hour=9, minute=20, second=0, microsecond=0)
    nine = nine if nine <= now else nine - timedelta(days=1)
    got = asyncio.run(_snap(nine))
    assert got["rating"] == "good" and datetime.fromisoformat(got["time"]).astimezone(divemap.TZ).hour == 9
    assert asyncio.run(_snap(now - timedelta(days=2))) is None


def test_dive_map_shows_recent_reports_and_survives_a_broken_log(client, monkeypatch):
    _fake_sources(monkeypatch)
    code = _code()
    client.post("/api/dive-log", json=_report(call="no_go"), headers=code)
    client.post("/api/dive-log", json=_report(site="ulua", dived_at=(datetime.now(timezone.utc) - timedelta(days=3)).isoformat()), headers=code)
    out = client.get("/api/dive-map").json()
    assert list(out["reports"]) == ["molokini"]
    assert {h["rating"] for s in out["sites"] if s["id"] == "molokini" for h in s["hours"]} <= {"good"}  # the report didn't change it

    def broken(now):
        raise OSError("disk")
    monkeypatch.setattr(divelog, "latest_by_site", broken)
    assert client.get("/api/dive-map").json()["reports"] is None
