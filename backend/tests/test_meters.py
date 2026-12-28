"""Meters, the tags that move them and what traits do to that (systems/meters.py). Run: python -m pytest -q tests/test_meters.py"""
import copy
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

from test_self_pity import DEFS, ST, T, wc                     # noqa: E402,F401
from brain.memory import store_memory                          # noqa: E402
from core import event_bus, scheduler                          # noqa: E402
from systems import home_presence as HP, insurance_market as IM, meters as M   # noqa: E402

H = 3600


def _lv(c, w, m):
    return M.level(c, m, w)


def _pass(c, w, hours, step=0.25):
    for _ in range(int(hours / step)):
        w["tick"] += int(step * H)
        M.refresh(c, w)


def test_an_event_moves_every_meter_it_lists_and_again_soon_counts_half(wc):
    w, c, _ = wc
    M.happened(c, w, "fired")
    assert _lv(c, w, "embarrassment") == 25 and _lv(c, w, "anger") == pytest.approx(15, abs=.1) and _lv(c, w, "joy") == 1
    M.happened(c, w, "fired")                                      # the same thing told twice
    assert _lv(c, w, "embarrassment") == 25
    w["tick"] += 600
    before = _lv(c, w, "embarrassment")
    M.happened(c, w, "fired")
    assert _lv(c, w, "embarrassment") == pytest.approx(before + 12.5, abs=.2)
    M.happened(c, w, ["not_a_tag", None, 3])                       # nothing, and no error


def test_a_trait_halves_or_adds_to_what_is_added_not_to_what_is_taken_off(wc):
    w, c, r = wc
    w["definitions"]["trait_templates"] = t = copy.deepcopy(DEFS["trait_templates"])
    t["loyal"]["meter_modifiers"] = {"joy": 50}
    t["honest"]["meter_modifiers"] = {"joy": 150}
    c["traits"], r["traits"] = ["loyal"], ["honest"]
    for x in (c, r):
        M.add(x, w, "joy", 40)
    assert (_lv(c, w, "joy"), _lv(r, w, "joy")) == (20, 60)
    for x in (c, r):
        M.add(x, w, "joy", -10)
    assert (_lv(c, w, "joy"), _lv(r, w, "joy")) == (10, 50)
    c["traits"] = ["loyal", "honest"]
    assert M.modifier(c, "joy", w) == 0.75                       # several multiply
    c["traits"], c["dynamic_traits"] = [], ["loyal"]             # one a state lends counts just the same
    assert M.modifier(c, "joy", w) == 0.5


def test_stress_added_anywhere_counts_by_their_traits(wc):
    w, c, _ = wc
    c["traits"] = ["resilient"]                                  # 70%
    M.refresh(c, w)
    c["stress"] += 20                                            # as some fifty places do
    M.refresh(c, w)
    assert c["stress"] == pytest.approx(14)
    c["stress"] -= 4
    M.refresh(c, w)
    M.refresh(c, w)
    assert c["stress"] == pytest.approx(10)


def test_a_new_meter_and_event_from_the_definitions_just_work(wc):
    w, c, _ = wc
    w["definitions"].update(meter_templates={**DEFS["meter_templates"], "pride": {"name": "Pride", "decay_points": 1}},
                            impression_templates={**DEFS["impression_templates"], "proud_of": {"meters": {"pride": 60, "boredom": -10}}},
                            event_templates={**DEFS["event_templates"], "cooked_dinner": {"impressions": {"proud_of": 50}}},
                            state_templates={"proud": {"name": "Proud", "severity": 5, "from": {"pride": 100}, "enter": 25, "leave": 15, "dynamic_traits": []},
                                             "neutral": DEFS["state_templates"]["neutral"]})
    store_memory(c, "I cooked for everyone", importance=0.5, tags=["cooked_dinner"], tick=T)
    M.refresh(c, w)
    assert _lv(c, w, "pride") == 30 and c["meter_levels"]["pride"] == 30
    ST.update(c, w)
    assert ST.mind(c) == "proud"
    w["tick"] += 20 * H
    assert _lv(c, w, "pride") == 10
    ST.update(c, w)
    assert ST.mind(c) == "neutral"


def test_time_alone_and_time_idle(wc):
    w, c, r = wc
    M.refresh(c, w)
    _pass(c, w, 5)
    assert _lv(c, w, "boredom") == pytest.approx(60, abs=1) and _lv(c, w, "loneliness") == pytest.approx(15, abs=1)
    c["activity"] = {"type": "do_hobby"}
    M.refresh(c, w)
    _pass(c, w, 1)
    assert _lv(c, w, "boredom") < 40
    _pass(c, w, 4)                                               # the same thing for too long
    assert _lv(c, w, "boredom") > 5
    c["activity"] = {"type": "sleep"}
    M.refresh(c, w)
    lonely = _lv(c, w, "loneliness")
    _pass(c, w, 8)
    assert _lv(c, w, "loneliness") == lonely and _lv(c, w, "boredom") == 1


def test_only_a_real_talk_with_someone_close_helps_loneliness(wc):
    w, c, r = wc
    c["relationships"] = {"robert": {"friendship": 80, "trust": 80}}
    talk = [{"speaker": x, "utterance": "..."} for x in ("joseph", "robert") * 4]
    for want, lines, left in (("catch_up", talk, 72), ("confide", talk[:4], 72), ("confide", talk, 25)):
        c["meters"] = {"loneliness": {"level": 80, "tick": w["tick"], "log": []}}
        M.talked(w, {"plan": {"speaker": {"intention": want}}}, lines, ["joseph", "robert"])
        assert _lv(c, w, "loneliness") == pytest.approx(left, abs=.1), want


def test_what_happens_to_them_reaches_the_meters(wc):
    """Until 2026-12-28 being walked in on, blushing, a birth... were announced through a module that didn't exist."""
    import core.event_handlers  # noqa: F401
    from core.events import emit
    w, c, r = wc
    r["partner_id"] = None
    emit("walked_in_on", {"participant_id": "joseph", "observer_id": "robert"}, w)
    emit("character_hired", {"character_id": "robert"})
    event_bus.flush(w)
    assert _lv(c, w, "embarrassment") >= 55 and _lv(r, w, "joy") == 55
    ST.update(c, w)
    assert ST.mind(c) == "embarrassed"
    ST.update(r, w)
    assert ST.mind(r) == "cheerful"


def test_focus_is_a_meter_like_any_other(wc):
    from systems.attention import adjust
    w, c, _ = wc
    assert _lv(c, w, "focus") == 80
    heard = adjust(c, w, 0.8)[0]
    M.happened(c, w, "death_close")
    assert _lv(c, w, "focus") == 30 and adjust(c, w, 0.8)[0] < heard
    c["activity"] = {"type": "sleep"}
    M.pass_time(c, w)
    w["tick"] += 2 * H
    M.pass_time(c, w)
    assert _lv(c, w, "focus") == 46
    c["states"] = {"anxious": {"since": 1}}                      # a state of mind changes what is added to it
    c["traits"] = c["dynamic_traits"] = []
    M.add(c, w, "focus", 10)
    assert _lv(c, w, "focus") == 52 and M.by_state(c, "focus", w) == {"anxious": 60}


def test_no_meter_moves_another(wc):
    w, c, _ = wc
    from systems.libido import tension_rate_per_day
    c["body"] = {"fatigue": 10, "sleep_debt": 10, "hunger": 10}
    c["states"], rate = {}, tension_rate_per_day(c, w)
    M.refresh(c, w)
    before = {m: _lv(c, w, m) for m in M.meters(w)}
    c["stress"], c["impulse_state"], c["self_pity"] = 100, {"anger_pressure": 1.0}, {"level": 100, "log": []}
    c["body"].update(fatigue=59, sleep_debt=59)
    M.refresh(c, w)
    moved = {m for m in M.meters(w) if _lv(c, w, m) != before[m]}
    assert moved == {"stress", "calm", "anger", "self_pity", "tiredness", "rested"} and tension_rate_per_day(c, w) == rate


def test_slights_alone_make_nobody_furious_or_violent(wc):
    from systems.grievances import add_grievance
    w, c, _ = wc
    c["traits"] = ["hot_tempered"]
    for _ in range(12):
        add_grievance(c, "robert", "contract_violated", w)
    assert _lv(c, w, "anger") <= 45.1
    add_grievance(c, "robert", "betrayed", w)
    assert 60 <= _lv(c, w, "anger") <= 70.1


def test_time_at_home_is_counted_from_when_they_come_and_go(wc):
    w, c, _ = wc
    w["households"][c["household_id"]]["home_id"] = c["building_id"] = "h1"
    w["sim_time"] = 1_000_000.0
    HP.count(c, w)
    w["sim_time"] += 6 * H
    HP.count(c, w, "shop")
    w["sim_time"] += 2 * H
    HP.count(c, w, "h1")
    assert HP.roll_over_home_presence_day(c, w) == pytest.approx(0.75)


def test_a_sales_call_is_decided_once_a_day_and_comes_in_office_hours(wc, monkeypatch):
    from systems import subscriptions
    w, c, _ = wc
    calls, made = [], []
    monkeypatch.setattr(subscriptions, "household_subscription", lambda hh, k: {"provider_company_id": "a", "service_id": "s0"})
    monkeypatch.setattr(IM, "offers", lambda w_, k, **kw: [{"company_id": "b", "service_id": "s1", "terms": {"sales_per_week": 5}}])
    monkeypatch.setattr(IM, "sales_call", lambda w_, hh, o, rng: calls.append((hh["id"], o["service_id"])))
    monkeypatch.setattr(IM.scheduler, "schedule_in", lambda w_, own, key, s, payload=None: made.append((key, s, payload)))
    hid = next(iter(w["households"]))
    w["households"] = {hid: {**w["households"][hid], "id": hid}}
    w["calendar"]["weekday"] = "Saturday"
    IM.sales_day(w)
    assert not made
    w["calendar"]["weekday"] = "Tuesday"
    IM.sales_day(w)
    key, s, payload = made[0]
    assert key == f"call:{hid}" and 1 * H <= s <= 9 * H and not calls
    IM.sales_day(w, {"key": key, "payload": payload})
    assert calls == [(hid, "s1")]


def test_the_checks_he_listed_run_once_a_day():
    import sim_loop  # noqa: F401
    for o in ("self_pity", "coping_habit", "relationship_strain", "insurance_sales", "addictions", "social_script", "riftscan",
              "agent_daily_wake", "memory_rollup", "investigations"):
        assert scheduler._recurring[o][0] == "daily", o
    assert scheduler._recurring["states"][0] == "hourly" and "home_presence" not in scheduler._recurring


# ── needs, decay, and what a state of mind makes of them ──────────────────────────────────────────────────────────────

def test_a_meter_loses_its_points_every_hour(wc):
    w, c, _ = wc
    M.add(c, w, "joy", 60)
    M.add(c, w, "loneliness", 60)
    w["tick"] += 3 * H
    assert _lv(c, w, "joy") == 45 and M.of(c, "loneliness", w)["level"] == 60
    w["definitions"]["meter_templates"] = copy.deepcopy(DEFS["meter_templates"])
    w["definitions"]["meter_templates"]["joy"].update(decay_points=20, decay_every_hours=6)
    w["tick"] += 2 * H - w["tick"] % (6 * H) % H
    joy, left = _lv(c, w, "joy"), 6 * H - w["tick"] % (6 * H)
    w["tick"] += left - 1                                        # six hours come round by the clock, not before
    assert _lv(c, w, "joy") == joy
    w["tick"] += 1
    assert _lv(c, w, "joy") == joy - 20


def test_each_meter_loses_its_points_as_often_as_it_does(wc):
    w, c, _ = wc
    w["definitions"]["meter_templates"] = {**DEFS["meter_templates"], **{f"m{h}": {"name": "M", "decay_points": 2, "decay_every_hours": h} for h in (1, 3, 6, 24)}}
    for h in (1, 3, 6, 24):
        M.add(c, w, f"m{h}", 90)
    _pass(c, w, 24)
    assert [_lv(c, w, f"m{h}") for h in (1, 3, 6, 24)] == [42, 74, 82, 88]
    from systems.body import sync_stress_decay
    c["stress"], c["_stress_decay_tick"] = 60, w["tick"]
    w["definitions"]["meter_templates"]["stress"] = {"decay_points": 10, "decay_every_hours": 3}
    for _ in range(6 * 60):
        w["tick"] += 60
        sync_stress_decay(c, w["tick"], w)
    assert c["stress"] == 40


def test_an_unmet_need_wears_on_them_and_counts_until_it_is_met(wc):
    from systems.lt_needs import satisfy_lt_need
    w, c, _ = wc
    c["lt_needs"] = {"adventure": {"points": 20, "frustration": 0.3, "last_satisfied_tick": 1}}
    M.refresh(c, w)
    assert M.modifier(c, "boredom", w) == 1
    c["lt_needs"]["adventure"]["frustration"] = 0.9
    M.refresh(c, w)
    assert M.modifier(c, "boredom", w) == 1.3 and M.by_need(c, "boredom", w) == {"adventure": 130}
    c["activity"] = {"type": "sleep"}
    M.pass_time(c, w)
    c["activity"] = {"type": "wash_dishes"}                       # 4 an hour for being busy, 1.5 for the need, x 1.3
    M.pass_time(c, w)
    M.add(c, w, "boredom", 10)
    b = _lv(c, w, "boredom")
    w["tick"] += H
    M.pass_time(c, w)
    assert _lv(c, w, "boredom") - b == pytest.approx(5.5 * 1.3, abs=.05)
    M.add(c, w, "boredom", 50)
    before = _lv(c, w, "boredom")
    satisfy_lt_need(c, "adventure", w)
    assert _lv(c, w, "boredom") == pytest.approx(before - 30) and _lv(c, w, "joy") == 12
    M.refresh(c, w)
    assert M.modifier(c, "boredom", w) == 1                      # gone the moment it is met


def test_hunger_and_lost_sleep_count_too(wc):
    w, c, _ = wc
    c["body"] = {"hunger": 80, "fatigue": 10, "sleep_debt": 0}
    M.refresh(c, w)
    assert M.modifier(c, "anger", w) == 1.4 and _lv(c, w, "focus") == 80
    c["body"]["hunger"] = 10
    M.refresh(c, w)
    assert M.modifier(c, "anger", w) == 1 and _lv(c, w, "joy") == 3


def test_a_state_of_mind_makes_needs_matter_more_or_less(wc):
    from brain import intentions as BI
    from systems.lt_needs import generate_lt_need_intentions
    w, c, _ = wc

    def prio(kind, p, **body):
        c["active_intentions"], c["body"] = [], body
        i = {"type": kind, "category": "survival", "priority": p, "reason": "r", "interrupts": True}
        BI.add_intention(c, i)
        return i["priority"], i["interrupts"]
    assert prio("eat_food", 65, hunger=65) == (65, True)
    c["states"] = {"depressed": {"since": 1}}
    assert prio("eat_food", 65, hunger=65) == (39, False) and prio("take_nap", 55)[0] == 82
    assert prio("eat_food", 88, hunger=95) == (88, True)          # starving: no state of mind makes that matter less
    c["states"] = {"lonely": {"since": 1}}
    c["active_intentions"] = []
    c["lt_needs"] = {n: {"points": 20, "frustration": 0.8, "last_satisfied_tick": 1} for n in ("solitude", "learning")}
    generate_lt_need_intentions(c, w)
    assert {i["type"] for i in c["active_intentions"]} == {"learn_something"}
    c["meter_levels"] = {"loneliness": 50}
    from systems.social import social_need_score
    assert social_need_score(c) == pytest.approx(0.85)
