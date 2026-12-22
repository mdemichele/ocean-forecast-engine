from datetime import datetime, timedelta, timezone

import pytest

from app.engine import swellmap
from app.engine.surf import ang_diff

NOW = datetime(2026, 12, 22, 5, 30, tzinfo=timezone.utc)


def _loc(lat, lon, parts, n=24):
    """An Open-Meteo style location with constant partitions {var: (hs, tp, dir)}."""
    start = NOW.replace(hour=0, minute=0)
    h = {"time": [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]}
    for var in swellmap.PARTITIONS.values():
        for k, field in enumerate(("height", "period", "direction")):
            h[f"{var}_{field}"] = [parts[var][k] if var in parts else None] * n
    return {"latitude": lat, "longitude": lon, "hourly": h}


def test_same_train_is_matched_when_points_rank_it_differently():
    nw, trade = (1.8, 15.0, 318), (1.5, 8.0, 65)
    locs = [_loc(21.4, -156 - i / 10, {"swell_wave": nw, "wind_wave": trade}) for i in range(3)]
    locs += [_loc(20.2, -156 - i / 10, {"swell_wave": trade, "secondary_swell_wave": (0.6, 14.0, 325)}) for i in range(3)]
    out = swellmap.build(locs, NOW)
    f = out["frames"][0]
    assert [s["tp_s"] for s in f["swells"]] == [pytest.approx(14.9, abs=0.2), 8.0]
    assert f["swells"][0]["hs_m"] == 1.8  # least shadowed height
    assert len(f["arrows"]) == 12
    assert {a["pt"] for a in f["arrows"] if a["train"] == 0} == set(range(6))


def test_direction_average_wraps_through_north():
    parts = [{"pt": i, "hs": 1.0, "tp": 12.0, "dir": d} for i, d in enumerate((350, 0, 10))]
    (s,) = swellmap.group(parts)
    assert abs(ang_diff(s["dir"], 0)) <= 1


def test_frames_start_at_current_three_hour_step_and_skip_missing_and_isolated_data():
    locs = [_loc(21, -156, {"swell_wave": (1.0, 12.0, 320)}) for _ in range(3)] + [_loc(21, -155, {})]
    locs.append(_loc(20, -157, {"swell_wave": (1.0, 14.0, 190)}))  # seen at one point only
    out = swellmap.build(locs, NOW)
    assert [f["time"][11:16] for f in out["frames"][:2]] == ["03:00", "06:00"]
    assert len(out["frames"][0]["swells"]) == 1
    assert len(out["frames"][0]["arrows"]) == 3


def test_points_are_unique():
    assert len(set(swellmap.POINTS)) == len(swellmap.POINTS)
