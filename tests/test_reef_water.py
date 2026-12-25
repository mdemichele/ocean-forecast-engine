import importlib.util
from datetime import date
from pathlib import Path

import pytest

from app.engine import divemap
from tests.test_divemap import _build, _sea

_spec = importlib.util.spec_from_file_location("build_reef_water", Path(__file__).parent.parent / "scripts" / "build_reef_water.py")
rw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rw)

HEAD = ["", "SampleID", "SiteName", "Station", "Region", "Date", "Turbidity", "TotalN", "TotalP", "NNN", "Lat", "Long"]


def _file(tmp_path, *rows):
    f = tmp_path / "export.tsv"
    f.write_text("\n".join("\t".join(map(str, r)) for r in (HEAD, *rows)) + "\n", encoding="utf-8")
    return f


def _row(turb="1.0", n="100", p="10", region="WM", station="AAA"):
    return [1, "x", "Beach", station, region, "04/23/24", turb, n, p, "5", 20.9, -156.6]


def test_phosphorus_copied_from_nitrogen_is_dropped_but_the_rest_is_kept(tmp_path):
    # Pohaku, April 23 2024, as published, then an ordinary sample
    samples, dropped = rw.read(_file(tmp_path, _row(turb="4.65", n="359.82", p="795.68"), _row(n="347.87", p="16.38")))
    assert dropped == 1
    assert samples[0]["phosphorus"] is None and samples[0]["murkiness"] == 4.65
    assert samples[1]["phosphorus"] == 16.38


def test_removed_and_blank_values_are_missing_not_zero(tmp_path):
    samples, _ = rw.read(_file(tmp_path, _row(turb="#N/A", p="")))
    assert samples[0]["murkiness"] is None and samples[0]["phosphorus"] is None


def test_only_maui_beaches_are_compared(tmp_path):
    samples, _ = rw.read(_file(tmp_path, _row(), _row(region="LN"), _row(region="MK")))
    assert len(samples) == 1


def test_level_is_a_third_of_the_beaches():
    beaches = [1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert [rw.level(v, beaches) for v in (1, 5, 9)] == ["low", "typical", "high"]
    assert rw.level(4, [4] * 9) == "typical"


def _years(value, first=2017, n=9):
    return [(date(y, m, 1), value(y - first, m)) for y in range(first, first + n) for m in (2, 5, 8, 11)]


def test_trend_sees_through_seasons_and_needs_enough_years():
    def season(m):
        return 50 if m in (2, 11) else 5
    assert rw.trend(_years(lambda y, m: season(m) + y)) == "rising"
    assert rw.trend(_years(lambda y, m: season(m) - 0.3 * y)) == "falling"
    assert rw.trend(_years(lambda y, m: season(m) + (3 if y % 2 else 0))) == "none"
    assert rw.trend(_years(lambda y, m: season(m))) == "none"
    assert rw.trend(_years(lambda y, m: y, n=5)) is None


def test_every_dive_site_with_a_station_has_water_and_molokini_has_none():
    want = {s["id"] for s in divemap.SITES if s.get("water_station")}
    assert set(divemap.WATER["sites"]) == want and "molokini" not in want
    for s in divemap.WATER["sites"].values():
        assert s["km"] < 2 and set(s["measures"]) == set(rw.MEASURES)
        assert max(s["measures"]["phosphorus"]["years"].values()) < 50  # the lab error would show here


@pytest.mark.parametrize("water", [{}, None])
def test_water_never_changes_a_rating(monkeypatch, water):
    sea = _sea(swell_wave=(0.3, 12.0, 330))
    before = _build(sea)
    dirty = {k: {"measures": {m: {"level": "high"} for m in rw.MEASURES}} for k in before} if water is None else water
    monkeypatch.setitem(divemap.WATER, "sites", dirty)
    after = _build(sea)
    assert {k: s["hours"] for k, s in after.items()} == {k: s["hours"] for k, s in before.items()}
