"""Checks at a time of one's own, and what gives way for a plan (core/spread.py, systems/making_room.py). Run: python -m pytest -q tests/test_spread.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import sim_loop                                                # noqa: E402,F401
from test_self_pity import DEFS, wc                            # noqa: E402,F401
from core import scheduler, spread                             # noqa: E402
from systems import driver_license as DL, making_room as MR, offgrid  # noqa: E402

H, DAY = 3600, 86400


def _timers(w, owner):
    return [e for e in scheduler.entries(w) if e["owner"].startswith(owner + ":") and e["key"] == spread.TURN] if hasattr(scheduler, "entries") else \
        [e for e in w["_schedule"]["by_key"].values() if e["owner"].startswith(owner + ":")]


def test_everyone_gets_a_time_of_their_own_in_office_hours():
    ran, w = [], {"tick": 10 * DAY, "characters": {str(i): {"id": str(i)} for i in range(40)}, "calendar": {}}
    from core.clock import seconds_into_day
    midnight = w["tick"] = w["tick"] - int(seconds_into_day(w))
    planned = []
    orig = scheduler.schedule_in
    try:
        scheduler.schedule_in = lambda w_, owner, key, s, payload=None: planned.append((owner, key, s))
        h = spread.daily("t", lambda c, w_: ran.append(c["id"]))
        h(w, {"owner": "t", "key": "recurring"})
        assert not ran and len(planned) == 40 and all(9 * H <= s <= 17 * H for _, _, s in planned) and len({s for _, _, s in planned}) > 30
        planned.clear()
        spread.hourly("t", lambda c, w_: None)(w, {"owner": "t", "key": "recurring"})
        assert all(60 <= s <= H for _, _, s in planned)
    finally:
        scheduler.schedule_in = orig
    h(w, {"owner": "t:7", "key": spread.TURN})
    assert ran == ["7"]
    for _ in range(200):
        at = (spread.some_day(w, (0, 6), (8, 19)) - midnight) % DAY
        assert 8 * H <= at <= 19 * H


def test_a_lesson_waits_for_sleep_and_isnt_all_at_once(wc, monkeypatch):
    w, c, _ = wc
    sent = []
    monkeypatch.setattr(offgrid, "send_offgrid", lambda *a: sent.append(1) or True)
    c["activity"] = {"type": "sleep"}
    st = {"next_action_tick": w["tick"]}
    DL._dispatch_lesson(c, w, st)
    assert not sent and w["tick"] < st["next_action_tick"] <= w["tick"] + 1800
    c["activity"] = {"type": "watch_tv"}
    DL._dispatch_lesson(c, w, st)
    assert sent


def test_what_was_dropped_is_picked_up_again(wc, monkeypatch):
    w, c, _ = wc
    from systems import activities, hobby_time
    c["activity"] = {"type": "read_book", "phase": "using", "phase_started_tick": w["tick"] - 600, "duration": 3600, "label": "reading"}
    MR.remember(c, w)
    assert c["_to_resume"]["left"] == 3000
    c["activity"] = None
    w["tick"] += 2 * H
    monkeypatch.setattr(hobby_time, "_free", lambda *_: True)
    monkeypatch.setattr(activities, "start_activity", lambda c_, w_, t: c_.update(activity={"type": t, "duration": 5400}) or True)
    MR._look(w, {"owner": f"resume:{c['id']}", "key": "look"})
    assert c["activity"]["type"] == "read_book" and c["activity"]["duration"] == 3000 and "_to_resume" not in c


def test_an_ordinary_house_rule_is_no_abuse_and_a_punishment_says_what_it_was(wc, monkeypatch):
    w, child, dad = wc
    from systems import child_care, family_roles, social_contracts as SC
    child["age"], child["age_group"] = 10, "child"
    monkeypatch.setattr(family_roles, "in_charge_of", lambda w_, a, b: a is dad and b is child)
    monkeypatch.setattr(family_roles, "kid_may_hold", lambda *a, **k: True, raising=False)
    child_care._ensure_departure_contract(child, [dad], w)
    assert not child["grievances"] and not w.get("social_issues")
    SC.create_authority_contract(dad["id"], child["id"], "grounding", {}, w)
    texts = [e["text"] for i in (w.get("social_issues") or {}).values() for e in i["evidence"]]
    assert all("grounded them" in t for t in texts), texts
    assert all(i["category"] != "abuse_of_authority" for i in (w.get("social_issues") or {}).values())


def test_the_old_ones_are_let_go(wc):
    w, child, dad = wc
    from systems import child_care
    child["grievances"] = [{"id": "g1", "event_type": "restricted_freedom", "details": {"convenience": "autonomy"}}, {"id": "g2", "event_type": "left_mess"}]
    issue = {"id": "i1", "category": "abuse_of_authority", "evidence": [{"ref": "g1"}], "conversation_ids": []}
    w["social_issues"] = {"i1": issue}
    child["issue_log"] = [dict(issue), {"id": "i2", "category": "household_responsibility"}]
    child_care._forgive_house_rule(child, w)
    assert [g["id"] for g in child["grievances"]] == ["g2"] and not w["social_issues"] and [i["id"] for i in child["issue_log"]] == ["i2"]
