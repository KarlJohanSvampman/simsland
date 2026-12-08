"""Calling in sick ~12 h ahead, the ledger (missed vs overtime), the boss's ultimatum and dismissal, performance reviews,
mental illness escalating with drink/drugs, and voicemails that say who called and why."""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import work_attendance as WA
from systems import voicemail as VM


def _world(hour=20, minute=0, day=8):
    return {"tick": 1_000_000, "sim_time": 1_000_000.0, "characters": {}, "households": {}, "definitions": {},
            "calendar": {"year": 2026, "month": 12, "day": day, "hour": hour, "minute": minute,
                         "minute_of_day": hour * 60 + minute, "weekday": "Tuesday"}}


def _worker(w, **kw):
    c = {"id": "p", "name": "Patrick Moore", "first_name": "Patrick", "age": 40, "employed": True, "job_id": "j1",
         "current_job_start_tick": 5, "company_id": None, "household_id": "h", "body": {"fatigue": 10},
         "schedule": {"week": {d: [{"activity": "work", "start": "09:00", "end": "17:00"}]
                               for d in ("monday", "tuesday", "wednesday", "thursday", "friday")}}}
    c.update(kw)
    w["characters"][c["id"]] = c
    w["households"]["h"] = {"members": [c["id"]]}
    return c


def _no_llm(monkeypatch, picks_up=True):
    import systems.conversation_interest as CI
    monkeypatch.setattr(CI, "check_conversation_interest", lambda *a, **k: (picks_up, "ok", None if picks_up else "busy"))
    import cpl.participants as P
    monkeypatch.setattr(P, "channel_open", lambda *a, **k: True)


def test_next_shift_and_decision_window():
    w = _world(hour=20)
    c = _worker(w)
    s = WA.next_shift(c, w)
    assert s["date"] == "2026-12-09" and s["in_min"] == 13 * 60 and s["minutes"] == 480
    w["calendar"].update(hour=21, minute=30, minute_of_day=21 * 60 + 30)
    assert WA.next_shift(c, w)["in_min"] <= WA.DECIDE_AHEAD_MIN


def test_well_goes_sick_stays(monkeypatch):
    w = _world(hour=21, minute=30)
    w["calendar"]["minute_of_day"] = 21 * 60 + 30
    c = _worker(w)
    assert WA.decide(c, w, WA.next_shift(c, w), rng=random.Random(1)) is None        # well: no chance
    c2 = _worker(w, id="q", health_state={"active_symptoms": {"flu": {}, "fever": {}, "cough": {}}})
    w["households"]["h"]["members"].append("q")
    import systems.workplace_npc as WN
    rec = WA.decide(c2, w, WA.next_shift(c2, w), rng=random.Random(0))
    assert rec and rec["kind"] == "work" and WA.called_in(c2, w, "work", "2026-12-09")
    a = c2["attendance"]
    assert a["sick_days"] == 1 and a["missed_min"] == 480
    assert WA.decide(c2, w, WA.next_shift(c2, w)) is None                            # decided once per shift


def test_caring_for_sick_child():
    w = _world()
    c = _worker(w)
    kid = {"id": "k", "first_name": "Kim", "age": 6, "household_id": "h",
           "health_state": {"active_symptoms": {"fever": {}, "vomiting": {}}}}
    w["characters"]["k"] = kid
    w["households"]["h"]["members"].append("k")
    p, reason, kind = WA.stay_home_chance(c, w, "work")
    assert p > 0.4 and kind == "caring" and "Kim" in reason


def test_ledger_and_ultimatum_then_fired(monkeypatch):
    _no_llm(monkeypatch, picks_up=False)                       # doesn't pick up: voicemail
    w = _world(hour=14)
    c = _worker(w, hourly_wage=20)
    WA.note_no_show(c, w, "overslept", 480)
    assert not WA.warned(c, w)
    WA.note_no_show(c, w, "lost track of time", 480)
    assert WA.warned(c, w)
    vm = [m for m in c["inbox"] if m["kind"] == "voicemail"]
    assert vm and "final warning" in vm[-1]["body"] and vm[-1]["body"].startswith("Hi Patrick, it's ")
    assert WA.balance_hours(c, w) == -16
    WA.note_no_show(c, w, "again", 480)
    assert not c["employed"] and any("fired" in m.get("body", "") or "letting you go" in m.get("body", "") for m in c["inbox"])


def test_departure_and_overtime_balance():
    w = _world(hour=9, minute=40)
    w["calendar"]["minute_of_day"] = 9 * 60 + 40
    c = _worker(w)
    WA.note_departure(c, w, 9 * 60)
    c["_trip_late"] = {"over": {"minutes": 90}}
    WA.note_shift_done(c, w)
    a = c["attendance"]
    assert a["late_starts"] == 1 and a["missed_min"] == 40 and a["overtime_min"] == 90
    assert round(WA.balance_hours(c, w), 2) == round(50 / 60, 2)
    assert WA.layoff_factor(c, w) < 1.0
    a["missed_min"] += 60 * 30
    assert WA.layoff_factor(c, w) > 1.5


def test_review_booking_and_outcomes(monkeypatch):
    _no_llm(monkeypatch)
    w = _world()
    c = _worker(w, hourly_wage=20.0)
    plan = WA.book_review(c, w, days_ahead=182, rng=random.Random(3))
    from datetime import date
    d = date.fromisoformat(plan["date"])
    assert d.weekday() < 5 and "09:00" <= plan["start"] <= "16:00" and plan["activity"] == "performance_review"
    c["attendance"] = None
    WA.ledger(c, w)["overtime_min"] = 25 * 60
    e = WA.review(c, w, rng=random.Random(1))
    assert e["outcome"].startswith(("a ", "promoted")) and c["hourly_wage"] > 20.0
    assert not c.get("attendance")                     # reset after the review
    assert WA._review_booked(c)
    a = WA.ledger(c, w)
    a["no_shows"], a["missed_min"] = 3, 30 * 60
    e = WA.review(c, w, rng=random.Random(1))
    assert e["outcome"] == "an attendance warning" and WA.warned(c, w)
    a = WA.ledger(c, w)
    a["no_shows"], a["missed_min"] = 2, 20 * 60
    e = WA.review(c, w, rng=random.Random(1))
    assert e["outcome"] == "dismissed" and not c["employed"]


def test_escalation_with_drink():
    w = _world()
    w["definitions"] = {"addiction_templates": {"alcohol": {"threshold": 5}},
                        "mental_health_templates": {"depression": {"severity": 6}}}
    c = _worker(w, mental_health=["depression"], stress=70, addictions={"alcohol": {"usages": 10}})
    before = WA.mental_severity(c, "depression", w)
    for _ in range(10):
        WA.escalate(c, w, rng=random.Random(5))
    assert c["mental_severity"]["depression"] > before + 0.2
    u, why = WA.unwell(c, w)
    assert u > 0.5 and "depression" in why


def test_voicemail_states_business(monkeypatch):
    w = _world()
    a = {"id": "a", "name": "Daniel Martinez", "first_name": "Daniel",
         "social_intentions": [{"intention": "make_amends", "target_id": "b", "subject": "the dishes"}]}
    b = {"id": "b", "name": "Rachel Martinez", "first_name": "Rachel"}
    w["characters"] = {"a": a, "b": b}
    import systems.conversation_motivation as CM
    monkeypatch.setattr(CM, "raise_intention", lambda *x, **k: None)
    text = VM.leave(w, a, b, said="Hey!")
    assert text == "Hi Rachel, it's Daniel. I wanted to say sorry about the dishes. Call me back when you get this."
    assert b["inbox"][-1]["body"] == text and any("voicemail" in s for s in b["cognition"]["staged_knowledge"])
    assert VM.leave(w, a, b, said="Can you pick up milk on the way home?").startswith("Hi Rachel, it's Daniel. Can you pick up milk")
