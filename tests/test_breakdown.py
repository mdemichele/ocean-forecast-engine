from datetime import datetime, timedelta, timezone

from app.engine import breakdown, rating

SPOT = {"id": "test", "name": "Test Reef", "island": "Maui", "region": "West", "tz": "Pacific/Honolulu",
        "ideal_face_ft": [3, 8], "break_type": "reef", "tide_pref": "mid"}
# 6 pm HST on Dec 21, so "today" has no light left and the breakdown should focus on Dec 22.
NOW = datetime(2026, 12, 22, 4, 0, tzinfo=timezone.utc)


def _hour(t, face, score, relation="offshore", speed=5.0):
    return {
        "time": t.strftime("%Y-%m-%dT%H:%MZ"), "hs_m": 1.0, "hs_lo_m": 0.9, "hs_hi_m": 1.1, "n_models": 5,
        "surf": {"face_ft_min": face - 1, "face_ft_max": face, "hawaiian_ft_min": 0, "hawaiian_ft_max": 0},
        "swells": [{"type": "swell_1", "hs_m": 1.0, "tp_s": 14.0, "dir": 200, "exposure": 0.9, "face_ft": face}],
        "wind": {"speed_kn": speed, "dir": 60, "relation": relation},
        "tide": {"ft": 1.0, "trend": "rising", "category": "mid"},
        "sst_c": 25.0,
        "rating": {"score": score, "label": rating.label(score)},
    }


def _forecast(fn, days=3, buoy=None):
    """Hourly forecast from 6 pm HST Dec 21; fn(local_hour, day_index) -> (face, score, relation, speed)."""
    hours, sun = [], []
    start = NOW
    for i in range(days * 24 + 6):
        t = start + timedelta(hours=i)
        lt = t - timedelta(hours=10)
        hours.append(_hour(t, *fn(lt.hour, (lt.date() - datetime(2026, 12, 22).date()).days)))
    for d in range(days + 1):
        day = datetime(2026, 12, 21, tzinfo=timezone.utc) + timedelta(days=d)
        sun.append({"sunrise": (day + timedelta(hours=17)).strftime("%Y-%m-%dT%H:%MZ"),       # 7 am HST
                    "sunset": (day + timedelta(days=1, hours=4)).strftime("%Y-%m-%dT%H:%MZ")})  # 6 pm HST
    return {"spot": SPOT, "generated_at": NOW.strftime("%Y-%m-%dT%H:%MZ"), "hours": hours, "sun": sun,
            "tides": [], "buoy": buoy}


def test_morning_window_and_afternoon_warning():
    def fn(h, d):
        return (5, 7.0, "offshore", 6) if h < 10 else (5, 3.0, "onshore", 15)
    b = breakdown.build(_forecast(fn), NOW)
    assert b["focus_date"] == "2026-12-22"
    assert b["best_window"]["text"] == "7–10 am"
    assert b["headline"] == breakdown.VERDICTS["Very Good"]
    when = next(s for s in b["sections"] if s["id"] == "when")["items"]
    assert when[0].startswith("Go tomorrow 7–10 am.")
    assert any("Avoid it after about 10 am" in w for w in when)


def test_flat_day():
    b = breakdown.build(_forecast(lambda h, d: (0.5, 0.0)), NOW)
    assert b["headline"] == breakdown.VERDICTS["Flat"]
    assert b["best_window"] is None


def test_steady_day_reads_as_all_day():
    b = breakdown.build(_forecast(lambda h, d: (3, 5.0)), NOW)
    assert b["best_window"]["text"] == "any time, it barely changes all day"
    assert b["outlook"][0]["window"] == "All day"


def test_pick_of_the_week_and_no_buoy_warning():
    b = breakdown.build(_forecast(lambda h, d: (8, 8.0) if d == 1 else (3, 4.0)), NOW)
    week = next(s for s in b["sections"] if s["id"] == "week")["items"][0]
    assert week.startswith("Wednesday looks like the pick of the week")
    sure = next(s for s in b["sections"] if s["id"] == "confidence")["items"]
    assert "no live buoy" in sure[1]


def test_size_words_match_rounded_range():
    assert breakdown.size_phrase({"face_ft_min": 1.6, "face_ft_max": 2.4}) == "knee to waist high (2–3 ft faces)"
    assert breakdown.size_phrase({"face_ft_min": 0.2, "face_ft_max": 0.8}) == "flat"
