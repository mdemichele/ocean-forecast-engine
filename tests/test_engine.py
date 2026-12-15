import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.engine import ensemble, rating, spectral, surf, tide, wind
from app.sources import ndbc


# ---------- spectral ----------

def _synthetic_two_swell():
    """Two swells: 1.5 m @ 14 s from 315 deg and 0.8 m @ 7 s from 60 deg."""
    freq = np.round(np.arange(0.03, 0.40, 0.005), 4)
    th = spectral.THETAS
    E = np.zeros((freq.size, th.size))
    for hs, tp, d0, sd in [(1.5, 14.0, 315, 12.0), (0.8, 7.0, 60, 20.0)]:
        fp = 1 / tp
        sf = np.exp(-0.5 * ((freq - fp) / (0.08 * fp + 0.004)) ** 2)
        dd = np.deg2rad((np.rad2deg(th) - d0 + 180) % 360 - 180)
        D = np.exp(-0.5 * (dd / np.deg2rad(sd)) ** 2)
        comp = sf[:, None] * D[None, :]
        m0 = (comp * spectral.bin_widths(freq)[:, None]).sum() * (2 * np.pi / th.size)
        E += comp * (hs / 4) ** 2 / m0
    return freq, E


def test_partition_recovers_two_swells():
    freq, E = _synthetic_two_swell()
    parts = spectral.partition(freq, E)
    assert len(parts) == 2
    big, small = parts
    assert big["hs"] == pytest.approx(1.5, rel=0.05)
    assert big["tp"] == pytest.approx(14.0, rel=0.06)
    assert abs(surf.ang_diff(big["dir"], 315)) < 5
    assert small["hs"] == pytest.approx(0.8, rel=0.08)
    assert abs(surf.ang_diff(small["dir"], 60)) < 6


def test_mem_peaks_at_mean_direction_and_normalises():
    # A unimodal sea from 300 deg: alpha1 = alpha2 = 300, fairly narrow.
    D = spectral.mem_distribution([300.0], [300.0], [0.85], [0.6])
    dth = 2 * np.pi / D.shape[1]
    assert D.sum() * dth == pytest.approx(1.0, rel=1e-6)
    peak = np.rad2deg(spectral.THETAS[np.argmax(D[0])])
    assert abs(surf.ang_diff(peak, 300)) <= 5


def test_mem_resolves_bimodal_better_than_mean():
    # Synthesize Fourier coefficients of an equal bimodal distribution (270 & 30 deg).
    th = spectral.THETAS
    dd = lambda d0: np.exp(-0.5 * (np.deg2rad((np.rad2deg(th) - d0 + 180) % 360 - 180) / np.deg2rad(12)) ** 2)
    Dtrue = dd(270) + dd(30)
    Dtrue /= Dtrue.sum()
    a1, b1 = (Dtrue * np.cos(th)).sum(), (Dtrue * np.sin(th)).sum()
    a2, b2 = (Dtrue * np.cos(2 * th)).sum(), (Dtrue * np.sin(2 * th)).sum()
    alpha1 = math.degrees(math.atan2(b1, a1)) % 360
    alpha2 = (math.degrees(math.atan2(b2, a2)) / 2) % 360
    D = spectral.mem_distribution([alpha1], [alpha2], [math.hypot(a1, b1)], [math.hypot(a2, b2)])[0]
    peaks = [np.rad2deg(th[i]) for i in range(len(th)) if D[i] > D[i - 1] and D[i] >= D[(i + 1) % len(th)] and D[i] > 0.3 * D.max()]
    assert len(peaks) == 2
    assert min(abs(surf.ang_diff(p, 270)) for p in peaks) < 10
    assert min(abs(surf.ang_diff(p, 30)) for p in peaks) < 10


def test_wave_power():
    # 2 m, 10 s -> ~19.6 kW/m
    assert spectral.wave_power_kw_per_m(2.0, 10.0) == pytest.approx(19.6, rel=0.02)


# ---------- ensemble ----------

def _times(n, start):
    return [start + timedelta(hours=i) for i in range(n)]


def test_bias_correction_and_weights():
    now = datetime(2026, 1, 10, 12, tzinfo=timezone.utc)
    times = _times(72 + 48, now - timedelta(hours=72))
    truth = np.array([2.0 + 0.5 * math.sin(i / 8) for i in range(len(times))])
    obs = {t: float(v) for t, v in zip(times, truth) if t <= now}
    models = {
        "ecmwf_wam": {"wave_height": list(truth * 1.3)},                          # 30 % too high, perfect shape
        "ncep_gfswave016": {"wave_height": list(truth + np.random.default_rng(0).normal(0, 0.3, len(times)))},  # noisy
    }
    ens = ensemble.build(times, models, obs, now)
    st = ens["stats"]
    assert st["ecmwf_wam"]["bias_ratio"] == pytest.approx(1 / 1.3, rel=0.06)
    assert st["ecmwf_wam"]["weight"] > st["ncep_gfswave016"]["weight"]
    i_now = times.index(now)
    assert ens["hs"][i_now] == pytest.approx(truth[i_now], rel=0.05)
    assert (ens["sigma"][i_now + 24:] >= ens["sigma"][i_now]).all()


def test_qc_rejects_zero_model_and_handles_no_obs():
    now = datetime(2026, 1, 10, 12, tzinfo=timezone.utc)
    times = _times(48, now - timedelta(hours=24))
    good = [1.5] * 48
    ens = ensemble.build(times, {"ecmwf_wam": {"wave_height": good}, "ncep_gfswave025": {"wave_height": [0.0] * 48}}, None, now)
    assert "ncep_gfswave025" not in ens["members"]
    assert ens["weights"] == {"ecmwf_wam": 1.0}
    assert ens["nudge"] is None


def test_partitions_rescaled_to_ensemble_energy():
    times = _times(1, datetime(2026, 1, 1, tzinfo=timezone.utc))
    models = {"ncep_gfswave016": {
        "wave_height": [2.0], "swell_wave_height": [1.2], "swell_wave_period": [14], "swell_wave_direction": [320],
        "wind_wave_height": [0.9], "wind_wave_period": [6], "wind_wave_direction": [60],
    }}
    parts, src = ensemble.partitions(times, models, {"ncep_gfswave016": 1.0}, np.array([3.0]))
    assert src == ["ncep_gfswave016"]
    assert math.sqrt(sum(p["hs"] ** 2 for p in parts[0])) == pytest.approx(3.0)


# ---------- surf ----------

PIPE = {"facing": 320, "window": [270, 40], "gain": 1.0}


def test_window_factor():
    assert surf.window_factor(320, [270, 40]) == 1.0
    assert surf.window_factor(180, [270, 40]) == 0.0
    assert surf.window_factor(270, [270, 40]) == pytest.approx(0.5)
    assert surf.window_factor(100, [0, 360]) == 1.0


def test_longer_period_breaks_bigger_and_shadowed_swell_is_small():
    long = surf.surf_at_spot([{"type": "swell_1", "hs": 2.0, "tp": 16, "dir": 320}], PIPE)
    short = surf.surf_at_spot([{"type": "swell_1", "hs": 2.0, "tp": 8, "dir": 320}], PIPE)
    shadow = surf.surf_at_spot([{"type": "swell_1", "hs": 2.0, "tp": 16, "dir": 180}], PIPE)
    assert long["face_ft_min"] > short["face_ft_min"] * 1.2
    assert shadow["face_ft_min"] < 0.5
    # 2 m @ 16 s straight in ~ 3.3 m breaking -> ~10-11 ft faces
    assert 9 < long["face_ft_min"] < 12
    assert long["hawaiian_ft_max"] == pytest.approx(long["face_ft_max"] / 2)


# ---------- wind / tide / rating ----------

def test_wind_classify():
    assert wind.classify(2, 270, 135)["relation"] == "glassy"
    assert wind.classify(12, 135, 135)["relation"] == "offshore"
    assert wind.classify(12, 315, 135)["relation"] == "onshore"
    assert wind.classify(12, 135, 135)["score"] > wind.classify(12, 315, 135)["score"]


def test_wind_ensemble_vector_mean():
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    w = {"times": [t], "models": {
        "a": {"wind_speed_10m": [10], "wind_direction_10m": [350], "wind_gusts_10m": [15]},
        "b": {"wind_speed_10m": [14], "wind_direction_10m": [10], "wind_gusts_10m": [None]},
    }}
    out = wind.build([t], w)[t]
    assert out["speed_kn"] == pytest.approx(12)
    assert abs(surf.ang_diff(out["dir"], 0)) < 2


def test_tide_cosine_interpolation():
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    hilo = [{"time": t0, "ft": 0.0, "type": "L"}, {"time": t0 + timedelta(hours=6), "ft": 2.0, "type": "H"},
            {"time": t0 + timedelta(hours=12), "ft": 0.2, "type": "L"}]
    c = tide.curve(hilo, [t0 + timedelta(hours=3), t0 + timedelta(hours=9)])
    assert c[t0 + timedelta(hours=3)]["ft"] == pytest.approx(1.0)
    assert c[t0 + timedelta(hours=3)]["trend"] == "rising"
    assert c[t0 + timedelta(hours=9)]["trend"] == "falling"


def test_rating_monotonic_in_wind_and_flat():
    good = rating.rate(10, [6, 20], 1.0, 14, 0.5, "any")
    blown = rating.rate(10, [6, 20], 0.2, 14, 0.5, "any")
    flat = rating.rate(0.5, [6, 20], 1.0, 14, 0.5, "any")
    assert good["score"] > blown["score"]
    assert flat["label"] == "Flat"


# ---------- parsers ----------

def test_ndbc_parsers():
    std = """#YY  MM DD hh mm WDIR WSPD GST  WVHT   DPD   APD MWD   PRES  ATMP  WTMP  DEWP  VIS PTDY  TIDE
#yr  mo dy hr mn degT m/s  m/s     m   sec   sec degT   hPa  degC  degC  degC  nmi  hPa    ft
2026 12 15 03 56  MM   MM   MM   1.9    13   7.7 323     MM    MM  24.8    MM   MM   MM    MM
2026 12 15 03 26  MM   MM   MM   1.7    13   7.5 320     MM    MM  24.8    MM   MM   MM    MM
"""
    obs = ndbc.parse_stdmet(std)
    assert obs[0]["hs"] == 1.9 and obs[0]["dir"] == 323 and obs[0]["wind_speed_kn"] is None
    hh = ndbc.hourly_hs(obs)
    assert hh[datetime(2026, 12, 15, 4, tzinfo=timezone.utc)] == 1.9
    assert hh[datetime(2026, 12, 15, 3, tzinfo=timezone.utc)] == 1.7
    spec = "#YY  MM DD hh mm Sep_Freq  < spec_1 (freq_1) ... >\n2026 12 15 04 00 9.999 0.000 (0.025) 0.050 (0.030) 1.102 (0.035)\n"
    rec = ndbc.parse_spectral(spec)
    assert rec[0][1] == [0.025, 0.03, 0.035] and rec[0][2][-1] == 1.102
