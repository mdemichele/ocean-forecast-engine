from datetime import datetime, timedelta

import pytest

from app import archive, verify


def _fc(issued: datetime, hs: float, obs: dict[str, float], spot_id="pipeline"):
    """A minimal forecast payload shaped like forecast.spot_forecast(include_raw=True)."""
    times = [issued + timedelta(hours=h) for h in range(0, 96, 6)]
    iso = [t.strftime("%Y-%m-%dT%H:%MZ") for t in times]
    return {
        "spot": {"id": spot_id, "gain": 1.1, "facing": 320, "window": [270, 40], "buoy": "51201"},
        "generated_at": issued.strftime("%Y-%m-%dT%H:%MZ"),
        "model_grid": {},
        "hours": [
            {
                "time": t, "hs_m": hs, "hs_lo_m": hs - 0.2, "hs_hi_m": hs + 0.2,
                "surf": {"face_ft_min": 4.0, "face_ft_max": 6.0},
                "swells": [{"type": "swell", "hs_m": hs, "tp_s": 14.0, "dir": 315.0}],
                "wind": {"speed_kn": 8.0, "dir": 120.0},
                "rating": {"score": 6.0},
            }
            for t in iso
        ],
        "raw_models": {"gfs_wave": [hs * 1.2] * len(iso)},
        "ensemble": {"stats": {}, "verification": {"times": iso, "obs": obs}},
        "buoy": {"id": "51201", "latest": None, "partitions": [], "spectrum_time": None},
    }


def test_snapshot_roundtrip(tmp_path):
    t0 = datetime(2026, 12, 20, 0)
    path = archive.write(archive.snapshot(_fc(t0, 2.0, {})), tmp_path)
    assert path.relative_to(tmp_path).as_posix() == "2026/12/20/00Z/pipeline.json.gz"
    (snap,) = verify.load(tmp_path)
    assert snap["schema"] == archive.SCHEMA
    assert snap["hours"][0]["face_ft"] == [4.0, 6.0]
    assert snap["spot_params"]["gain"] == 1.1


def test_later_buoy_obs_verify_earlier_forecast(tmp_path):
    t0 = datetime(2026, 12, 20, 0)
    t1 = t0 + timedelta(days=2)
    # Day-0 run forecasts 2.0 m (ensemble) and 2.4 m (raw GFS-Wave); the buoy obs only
    # arrive in the day-2 run's history, which reports 2.5 m for the whole span.
    obs = {(t0 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%MZ"): 2.5 for h in range(0, 49)}
    archive.write(archive.snapshot(_fc(t0, 2.0, {})), tmp_path)
    archive.write(archive.snapshot(_fc(t1, 2.5, obs)), tmp_path)

    report = verify.score(verify.load(tmp_path))
    ens = report["ensemble"]
    # 4 day-0 hours miss by -0.5 m; the day-2 run has obs only for its first hour (0.0 m)
    assert ens["0-24h"]["bias_m"] == pytest.approx(-0.4)
    assert ens["0-24h"]["n"] == 5
    assert ens["1-2d"]["bias_m"] == pytest.approx(-0.5)
    assert ens["1-2d"]["ratio"] == pytest.approx(0.8)
    assert report["gfs_wave"]["1-2d"]["bias_m"] == pytest.approx(-0.1)
    assert "ensemble" in verify.table(report)


def test_lead_bins():
    assert verify._bin(0) == "0-24h"
    assert verify._bin(100) == "3-5d"
    assert verify._bin(383) == "10-16d"
    assert verify._bin(-1) is None
