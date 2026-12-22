"""Plain-English breakdown of a spot forecast.

Turns the numbers from ``forecast.spot_forecast`` into guidance a surfer can act on:
is it worth going, when to go, what is in the water, what the wind and tide will do,
who it suits, and how the week looks. Rule-based, so it needs no API keys and every
sentence traces back to a number in the forecast.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

M_TO_FT = 3.28084
COMPASS = ["north", "north-northeast", "northeast", "east-northeast", "east", "east-southeast", "southeast",
           "south-southeast", "south", "south-southwest", "southwest", "west-southwest", "west",
           "west-northwest", "northwest", "north-northwest"]
GOOD_WIND = ("glassy", "offshore", "cross-offshore")
BAD_WIND = ("cross-onshore", "onshore")
WINDOW_DROP = 0.75  # rating points below the best hour that still count as the best window


def _t(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def compass_words(deg: float | None) -> str:
    if deg is None:
        return "an unknown direction"
    return COMPASS[round((deg % 360) / 22.5) % 16]


def clock(t: datetime, minutes: bool = False) -> str:
    h = t.hour % 12 or 12
    ampm = "am" if t.hour < 12 else "pm"
    return f"{h}:{t.minute:02d} {ampm}" if minutes else f"{h} {ampm}"


def span(start: datetime, end: datetime) -> str:
    """'6–9 am', '11 am–1 pm'."""
    a, b = clock(start), clock(end)
    if a[-2:] == b[-2:]:
        a = a[:-3]
    return f"{a}–{b}"


def body_size(face_ft: float) -> str:
    for top, words in [(1, "flat"), (2, "ankle to knee high"), (3, "knee to waist high"), (4, "waist to chest high"),
                       (5, "chest to head high"), (7, "head high"), (10, "overhead"), (14, "well overhead"),
                       (20, "double overhead"), (30, "triple overhead")]:
        if face_ft < top:
            return words
    return "giant"


def size_phrase(surf: dict) -> str:
    lo, hi = surf["face_ft_min"], surf["face_ft_max"]
    if hi < 1:
        return "flat"
    a = max(0, round(lo))
    b = max(a + 1, round(hi))
    return f"{body_size((a + b) / 2)} ({a}–{b} ft faces)"


VERDICTS = {
    "Flat": "Flat. Not worth the drive.",
    "Very Poor": "Very poor. Better to skip it.",
    "Poor": "Poor. Only if you're desperate.",
    "Poor to Fair": "Poor to fair. Fun if you keep expectations low.",
    "Fair": "Fair. Worth a quick session.",
    "Fair to Good": "Fair to good. Worth going.",
    "Good": "Good. Definitely worth going.",
    "Very Good": "Very good. Make time for it.",
    "Good to Epic": "Firing. Drop what you're doing.",
    "Epic": "Epic. One of the best days of the season.",
}
ALL_DAY_HOURS = 8  # a best window this long means conditions barely change


def window_text(w: dict) -> str:
    if len(w["hours"]) >= ALL_DAY_HOURS:
        return "any time, it barely changes all day"
    return span(w["start"], w["end"])


def swell_words(p: dict) -> str:
    if p["type"] == "wind_wave":
        kind = "local wind chop"
    elif p["tp_s"] >= 13:
        kind = "long-period groundswell"
    elif p["tp_s"] >= 10:
        kind = "mid-period swell"
    else:
        kind = "short-period windswell"
    return (f"{p['hs_m'] * M_TO_FT:.1f} ft of {kind} from the {compass_words(p['dir'])} "
            f"at {p['tp_s']:.0f} seconds")


def wind_words(hours: list[dict]) -> str | None:
    ws = [h["wind"] for h in hours if h.get("wind")]
    if not ws:
        return None
    speed = sum(w["speed_kn"] for w in ws) / len(ws)
    mid = ws[len(ws) // 2]
    if speed < 4:
        return "glassy, under 4 kt"
    strength = "light" if speed < 8 else "moderate" if speed < 15 else "strong" if speed < 22 else "very strong"
    return f"{strength} and {mid['relation']}, about {speed:.0f} kt from the {compass_words(mid['dir'])}"


def best_window(day: list[dict]) -> dict | None:
    """The best-rated hour, widened to neighbours within WINDOW_DROP of it."""
    if not day:
        return None
    i = max(range(len(day)), key=lambda k: day[k]["rating"]["score"])
    floor = day[i]["rating"]["score"] - WINDOW_DROP
    a = b = i
    while a > 0 and day[a - 1]["rating"]["score"] >= floor:
        a -= 1
    while b < len(day) - 1 and day[b + 1]["rating"]["score"] >= floor:
        b += 1
    return {"start": day[a]["_lt"], "end": day[b]["_lt"] + timedelta(hours=1), "best": day[i], "hours": day[a:b + 1]}


def _daylight(f: dict, tz: ZoneInfo) -> dict[date, list[dict]]:
    """Forecast hours grouped by local date, keeping only hours between sunrise and sunset."""
    sun = {}
    for s in f.get("sun", []):
        rise, set_ = _t(s["sunrise"]).astimezone(tz), _t(s["sunset"]).astimezone(tz)
        sun[rise.date()] = (rise, set_)
    days: dict[date, list[dict]] = {}
    for h in f["hours"]:
        lt = _t(h["time"]).astimezone(tz)
        rise, set_ = sun.get(lt.date(), (lt.replace(hour=6, minute=0), lt.replace(hour=18, minute=30)))
        # An hour counts if most of it is light.
        if lt + timedelta(minutes=30) >= rise and lt + timedelta(minutes=30) <= set_:
            days.setdefault(lt.date(), []).append({**h, "_lt": lt})
    return days


def _day_name(d: date, today: date) -> str:
    if d == today:
        return "today"
    if d == today + timedelta(days=1):
        return "tomorrow"
    return d.strftime("%A")


def _who_for(spot: dict, face: float) -> str:
    lo, hi = spot["ideal_face_ft"]
    reef = spot["break_type"] in ("reef", "point")
    if face < 1:
        return "Nobody today. There's nothing to ride."
    if face < 3:
        who = "Beginners and longboarders will have the most fun."
        if reef:
            who += " It's a reef bottom, so watch your footing and fins on the inside."
        return who
    if face < 6:
        return ("Intermediate surfers and up. Beginners should stay on the inside or pick a mellower day."
                if reef else "Most surfers can handle this. Beginners should stick to the smaller whitewater.")
    if face < 10:
        return "Experienced surfers only. Expect strong currents and heavy sets."
    return "Experts only. This is serious, dangerous surf. Watch from the beach if in doubt."


def _wetsuit(sst_c: float | None) -> str | None:
    if sst_c is None:
        return None
    f = sst_c * 9 / 5 + 32
    gear = ("boardshorts or a bikini" if f >= 76 else "boardshorts, maybe a thin top" if f >= 72
            else "a spring suit or 2 mm top" if f >= 66 else "a 3/2 full suit" if f >= 58 else "a 4/3 full suit or thicker")
    return f"The water is about {f:.0f}°F. Wear {gear}."


def build(f: dict, now: datetime | None = None) -> dict:
    spot = f["spot"]
    tz = ZoneInfo(spot.get("tz", "UTC"))
    now_lt = (now or _t(f["generated_at"])).astimezone(tz)
    today = now_lt.date()
    days = _daylight(f, tz)
    dates = sorted(d for d in days if d >= today)
    if not dates:
        return {"spot": spot, "generated_at": f["generated_at"], "headline": "No forecast available.",
                "summary": "", "sections": [], "outlook": []}

    # Focus on today unless there's under two hours of light left, then tomorrow.
    focus = dates[0] if len(days[dates[0]]) >= 2 or len(dates) == 1 else dates[1]
    day = days[focus]
    win = best_window(day)
    best = win["best"]
    fname = _day_name(focus, today)
    score, label = best["rating"]["score"], best["rating"]["label"]

    headline = VERDICTS[label]
    summary = (f"Expect {size_phrase(best['surf'])} {fname}. At its best it rates {label.lower()} ({score:.1f}/10)."
               if label != "Flat" else f"Little to no surf {fname}.")

    sections = []

    # Best time to go
    when = []
    if label != "Flat":
        cond = [size_phrase(best["surf"])]
        if best.get("wind"):
            cond.append(f"{best['wind']['relation']} wind at {best['wind']['speed_kn']:.0f} kt")
        if best.get("tide"):
            cond.append(f"{best['tide']['category']} tide, {best['tide']['trend']}")
        when.append(f"Go {fname} {window_text(win)}. Expect {', '.join(cond)}.")
        rough = [h for h in day if h.get("wind") and h["wind"]["relation"] in BAD_WIND and h["wind"]["speed_kn"] >= 10
                 and h["_lt"] >= win["end"]]
        if rough and best.get("wind") and best["wind"]["relation"] not in BAD_WIND:
            when.append(f"Avoid it after about {clock(rough[0]['_lt'])}, when the wind turns "
                        f"{rough[0]['wind']['relation']} and chops it up.")
        nxt = [d for d in dates if d > focus][:1]
        if nxt:
            w2 = best_window(days[nxt[0]])
            when.append(f"{_day_name(nxt[0], today).capitalize()}: best {window_text(w2)}, "
                        f"{size_phrase(w2['best']['surf'])}, rated {w2['best']['rating']['label'].lower()}.")
    else:
        when.append("There's no good window. Check back in a few days.")
    sections.append({"id": "when", "title": "Best time to go", "items": when})

    # What's in the water
    water = []
    swells = [p for p in best["swells"] if p["hs_m"] * M_TO_FT >= 0.5][:2]
    for k, p in enumerate(swells):
        line = ("Mostly " if k == 0 else "Also ") + swell_words(p) + "."
        if p["exposure"] < 0.35:
            line += " The break is largely sheltered from that direction, so little of it reaches the lineup."
        water.append(line)
    if not swells:
        water.append("No meaningful swell is reaching this break.")
    upcoming = [max(h["surf"]["face_ft_max"] for h in days[d]) for d in dates[dates.index(focus):][:3]]
    if len(upcoming) >= 2:
        a, b = upcoming[0], max(upcoming[1:])
        trend = ("building" if b > a * 1.25 + 0.3 else "dropping" if b < a * 0.75 - 0.3 else "holding steady")
        water.append(f"The surf is {trend} over the next couple of days.")
    sections.append({"id": "swell", "title": "What's in the water", "items": water})

    # Wind
    morning = [h for h in day if h["_lt"].hour < 11]
    midday = [h for h in day if 11 <= h["_lt"].hour < 14]
    afternoon = [h for h in day if h["_lt"].hour >= 14]
    wind = [f"{name}: {words}." for name, part in (("Morning", morning), ("Midday", midday), ("Afternoon", afternoon))
            if part and (words := wind_words(part))]
    if wind:
        if morning and afternoon and morning[0].get("wind") and afternoon[-1].get("wind"):
            if (morning[0]["wind"]["relation"] in GOOD_WIND and afternoon[-1]["wind"]["relation"] not in GOOD_WIND):
                wind.append("Typical pattern: clean early, then the wind picks up. Get out early.")
        sections.append({"id": "wind", "title": "Wind", "items": wind})

    # Tide
    tide = []
    events = [(e, _t(e["time"]).astimezone(tz)) for e in f.get("tides", [])]
    events = [(e, t) for e, t in events if t.date() == focus and 5 <= t.hour <= 20]
    if events:
        line = ", ".join(f"{'high' if e['type'] == 'H' else 'low'} {clock(t, True)} ({e['ft']:.1f} ft)" for e, t in events)
        tide.append(line[0].upper() + line[1:] + ".")
    pref = spot.get("tide_pref", "any")
    tide.append({"low": "This break works best on the lower tides.",
                 "high": "This break works best on the higher tides.",
                 "mid": "This break works best around mid tide. Aim for the hours between the high and low.",
                 }.get(pref, "The tide doesn't make much difference here."))
    sections.append({"id": "tide", "title": "Tide", "items": tide})

    # Who it's for
    mid_face = (best["surf"]["face_ft_min"] + best["surf"]["face_ft_max"]) / 2
    who = [_who_for(spot, mid_face)]
    if (suit := _wetsuit(best.get("sst_c"))):
        who.append(suit)
    sections.append({"id": "who", "title": "Who it's for", "items": who})

    # Confidence
    hs, lo, hi = best["hs_m"] or 0, best["hs_lo_m"] or 0, best["hs_hi_m"] or 0
    # Relative spread alone overstates doubt in small surf, so a small absolute spread also counts.
    rel, ft = (hi - lo) / hs if hs else 1, (hi - lo) * M_TO_FT
    conf = "high" if rel < 0.3 or ft < 1 else "moderate" if rel < 0.6 or ft < 2.5 else "low"
    sure = [f"Confidence is {conf}: the {best['n_models']} wave models agree "
            f"{'closely' if conf == 'high' else 'reasonably well' if conf == 'moderate' else 'poorly'}."]
    if f.get("buoy") and f["buoy"].get("latest"):
        sure.append(f"The forecast is checked against live readings from buoy {f['buoy']['id']}.")
    else:
        sure.append("There's no live buoy for this spot, so the models haven't been corrected against "
                    "real observations. Treat sizes as a rough guide.")
    sections.append({"id": "confidence", "title": "How sure are we", "items": sure})

    # Week ahead
    outlook = []
    for d in dates[:7]:
        w = best_window(days[d])
        b = w["best"]
        outlook.append({
            "date": d.isoformat(), "name": _day_name(d, today).capitalize(),
            "size": size_phrase(b["surf"]), "label": b["rating"]["label"], "score": b["rating"]["score"],
            "window": ("All day" if len(w["hours"]) >= ALL_DAY_HOURS else span(w["start"], w["end"]))
                      if b["rating"]["label"] != "Flat" else None,
        })
    later = [o for o in outlook if o["date"] != focus.isoformat()]
    if later:
        top = max(later, key=lambda o: o["score"])
        if top["score"] >= score + 1:
            sections.append({"id": "week", "title": "Looking ahead", "items": [
                f"{top['name']} looks like the pick of the week: {top['size']}, rated {top['label'].lower()}."]})
        elif all(o["score"] < score - 1 for o in later):
            sections.append({"id": "week", "title": "Looking ahead", "items": [
                f"{fname.capitalize()} is the best day this week. Don't wait."]})

    return {
        "spot": spot,
        "generated_at": f["generated_at"],
        "focus_date": focus.isoformat(),
        "headline": headline,
        "summary": summary,
        "score": score,
        "label": label,
        "best_window": {"start": win["start"].isoformat(), "end": win["end"].isoformat(),
                        "text": window_text(win)} if label != "Flat" else None,
        "sections": sections,
        "outlook": outlook,
    }
