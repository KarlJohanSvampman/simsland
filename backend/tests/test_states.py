"""States and the traits they lend (systems/states.py). Run: python -m pytest -q tests/test_states.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

from test_self_pity import DEFS, SP, ST, T, wc                 # noqa: E402,F401
from brain import intentions as BI              # noqa: E402
from brain.memory import store_memory                          # noqa: E402
from systems import coping, meters as M, personality_profile as PP          # noqa: E402


def _in(c, w, **pity):
    if "level" in pity:
        SP.of(c)["level"] = pity["level"]
    ST.update(c, w)
    return set(c["states"])


def test_every_state_is_made_of_things_that_exist():
    from systems import meters as M
    d, T_ = ST.data(), DEFS["trait_templates"]
    assert sum(bool(s.get("default")) for s in d["states"].values()) == 1 and ST.default(d["states"]) == "neutral"
    sev = [s["severity"] for s in d["states"].values()]
    assert len(set(sev)) == len(sev) == 16
    for sid, s in d["states"].items():
        assert set(s["from"]) <= M.names(), sid
        assert s.get("default") or s["leave"] < s["enter"] <= sum(p for p in s["from"].values() if p > 0), sid
        assert all(T_[t]["kind"] in ("dynamic", "both") and t in d["trait_means"] for t in s["dynamic_traits"]), sid
    assert all(t["kind"] in ("permanent", "dynamic", "both") and set(t["meter_modifiers"]) <= set(M.meters()) for t in T_.values())
    assert all(set(t["meters"]) <= set(M.meters()) for t in DEFS["tag_templates"].values())


def test_one_state_at_a_time_and_only_a_more_severe_one_takes_over(wc):
    w, c, _ = wc
    assert _in(c, w, level=70) == {"sad"}
    c["impulse_state"] = {"anger_pressure": 0.5}                 # enough for irritable, which is less severe
    assert _in(c, w) == {"sad"}
    c["impulse_state"]["anger_pressure"] = 0.7
    assert _in(c, w) == {"furious"}
    c["impulse_state"]["anger_pressure"] = 0.5                   # over it, but it hasn't ended
    assert _in(c, w) == {"furious"}
    c["impulse_state"]["anger_pressure"] = 0.1                   # it has: all of them are looked at again
    assert _in(c, w) == {"sad"}
    c["states"] = {"content": {"since": 1}, "sad": {"since": 5}}     # an older save, with two
    assert _in(c, w) == {"sad"} and c["states"]["sad"]["since"] == 5


def test_nothing_applies_is_neutral(wc):
    w, c, _ = wc
    c["stress"] = c["_stress_slow"] = 30
    c["_stress_slow_ts"], c["body"] = T, {"fatigue": 60, "sleep_debt": 0}
    c["meters"] = {"boredom": {"level": 50, "tick": T, "log": []}}
    assert _in(c, w) == {"neutral"} and ST.mind(c) == "neutral" and c["mood"]["name"] == "Neutral" and c["dynamic_traits"] == []


def test_a_state_cannot_lend_a_permanent_trait_nor_a_person_keep_a_dynamic_one(wc):
    import copy
    w, c, _ = wc
    w["definitions"]["trait_templates"] = copy.deepcopy(DEFS["trait_templates"])
    assert "withdrawn" in (_in(c, w, level=70) and c["dynamic_traits"])
    w["definitions"]["trait_templates"]["withdrawn"]["kind"] = "permanent"
    _in(c, w)
    assert "withdrawn" not in c["dynamic_traits"] and "apathetic" in c["dynamic_traits"]
    from systems.character_gen import _random_traits
    for _ in range(40):
        assert not {t for t in _random_traits(w["definitions"]) if ST.kind(t, w) == "dynamic"}


def test_sad_starts_high_ends_lower_and_takes_its_traits_with_it(wc):
    w, c, _ = wc
    assert "sad" not in _in(c, w, level=55)
    assert "sad" in _in(c, w, level=70) and "self_destructive" in c["dynamic_traits"]
    assert "sad" in _in(c, w, level=55)                         # no flicker: it takes less to stay than to start
    assert c["mood"]["id"] == "sad"
    assert ST.mind(c) == "sad"
    assert "sad" not in _in(c, w, level=30) and "self_destructive" not in c["dynamic_traits"]
    assert c["traits"] == [] and (c["mood"] or {}).get("id") != "sad"


def test_depressed_is_a_stronger_sad_made_of_more(wc):
    w, c, _ = wc
    _in(c, w, level=80)
    sad = {k: ST.lean(c, k) for k in ("substances", "chores", "quarrel")}
    c["_stress_slow"], c["_stress_slow_ts"], c["stress"] = 80, T, 80
    c["lt_needs"] = {k: {"frustration": 0.9} for k in ("creative", "nature", "learning")}
    held = _in(c, w)
    assert "depressed" in held and "sad" not in held and c["mood"]["id"] == "depressed"
    assert ST.lean(c, "substances") > sad["substances"] > 1 > sad["chores"] > ST.lean(c, "chores") and ST.lean(c, "quarrel") > sad["quarrel"]
    SP.of(c)["level"] = 0
    c["states"], c["mental_health"] = {}, ["depression"]
    w["definitions"]["mental_health_templates"] = DEFS["mental_health_templates"]
    assert "depressed" in _in(c, w)                             # the illness, without any self-pity
    c["mental_health"] = []
    assert "depressed" not in _in(c, w, level=0)                # unmet needs and stress alone don't make it


def test_self_destructive_makes_drink_likelier_for_adults_not_the_young(wc):
    w, c, _ = wc
    before = coping.susceptibility(c, w)
    _in(c, w, level=80)
    assert coping.susceptibility(c, w) > before * 1.4
    c["age"] = 15
    _in(c, w)
    assert "sad" in c["states"] and "self_destructive" not in c["dynamic_traits"] and ST.lean(c, "substances") == 1


def test_furious_comes_from_what_was_just_done_to_them_and_passes(wc):
    from systems.grievances import add_grievance
    w, c, _ = wc
    _in(c, w)
    assert ST.mind(c) in ("energized", "focused", "content", "neutral")
    add_grievance(c, "robert", "betrayed", w, severity=12)
    assert 0 < c["stress"] <= 6                                 # it costs them, in stress
    assert "furious" in _in(c, w) and ST.mind(c) == "furious" and ST.why(c) == "Robert: a betrayal"
    assert not any(ST.data()["states"][s]["polarity"] == "positive" for s in c["states"])
    w["tick"] += 3 * 3600
    assert "furious" not in _in(c, w)                           # the grievance is still there; the fury isn't
    assert c["grievances"]


def test_a_broken_promise_irritates_even_a_big_one(wc):
    from systems.grievances import add_grievance
    w, c, _ = wc
    c["stress"], c["body"] = 15, {"fatigue": 45, "sleep_debt": 20}
    add_grievance(c, "robert", "broke_promise", w)
    assert "furious" not in _in(c, w) and ST.mind(c) == "irritable" and ST.why(c) == "Robert: a broken promise"
    c["states"] = {}
    add_grievance(c, "robert", "contract_violated", w)           # these weigh 2.5 times as much
    assert "furious" not in _in(c, w)
    w["tick"] += 3 * 3600
    assert "irritable" not in _in(c, w)
    add_grievance(c, "robert", "threatened", w)
    assert "furious" in _in(c, w)


def test_left_mess_does_nothing_much(wc):
    w, c, _ = wc
    c["grievances"] = [{"caused_by": "robert", "weight": 3, "severity": 3, "event_type": "left_mess", "tick": T}]
    assert not {"furious", "irritable"} & _in(c, w)


def test_a_small_thing_does_not_and_pent_up_anger_does(wc):
    w, c, _ = wc
    c["grievances"] = [{"caused_by": "robert", "weight": 3, "severity": 3, "event_type": "left_mess", "tick": T}]
    assert "furious" not in _in(c, w)
    c["impulse_state"] = {"anger_pressure": 0.7}
    assert "furious" in _in(c, w)


def test_there_is_one_state_of_mind_and_no_heat(wc):
    from brain.context_builder import build_scene_description
    from brain.perception import perceived_emotion
    w, c, r = wc
    c.update(emotion="annoyed", emotional_temperature=88, emotion_causes=[{"why": "x"}])      # an older save
    c["stress"], c["body"] = 70, {"fatigue": 90, "sleep_debt": 60}
    w["definitions"]["mood_templates"] = {}
    _in(c, w)
    assert not {"emotion", "emotional_temperature", "emotion_causes"} & set(c)
    assert ST.mind(c) in ("irritable", "anxious") and ST.mind({}) == "neutral"
    assert perceived_emotion(r, {"id": "x", "mood": {"id": "irritable"}}) in ("irritated", "impatient", "tense")
    import importlib.util
    assert importlib.util.find_spec("brain.emotion") is None


def test_kind_and_nasty_texts_move_stress(wc):
    from systems.sms_emotion import apply_sms_emotion
    w, c, r = wc
    c["stress"] = 20
    apply_sms_emotion(c, r, "you idiot")
    assert c["stress"] == 23
    apply_sms_emotion(c, r, "thanks, love you")
    assert c["stress"] == 22


def test_the_moods_that_never_happened(wc):
    w, c, r = wc
    store_memory(c, "I got the promotion!", importance=0.8, tags=["promotion"], tick=T)
    M.refresh(c, w)
    assert "cheerful" in _in(c, w)
    w["tick"] = T + 16 * 3600
    assert "cheerful" not in _in(c, w)
    store_memory(c, "I fell over in front of everyone", importance=0.5, tags=["embarrassed"], tick=w["tick"])
    M.refresh(c, w)
    assert "embarrassed" in _in(c, w)
    c["relationships"] = {"robert": {"kinship": "sibling"}}
    from systems.meters import on_death
    on_death(r, w)
    assert "grieving" in _in(c, w) and c["mood"]["id"] == "grieving"
    w["tick"] += 30 * 86400
    assert "grieving" not in _in(c, w)


def test_what_matters_shifts_with_the_state(wc):
    w, c, _ = wc

    def prio(cat, t="x"):
        c["active_intentions"] = []
        i = {"type": t, "category": cat, "priority": 50, "reason": "r"}
        BI.add_intention(c, i)
        BI.add_intention(c, i)                                  # raised again: counted once
        return c["active_intentions"][0]["priority"]
    c["states"], c["dynamic_traits"] = {}, []
    assert prio("social") == prio("leisure") == 50
    c["meters"] = {"loneliness": {"level": 80, "tick": T, "log": []}}
    assert "lonely" in _in(c, w) and prio("social") == 60
    c["meters"] = {}
    _in(c, w, level=80)
    assert prio("social") < 50 and prio("survival") == 50 and prio("social", "apologize") == 50


def test_traits_that_are_states_leave_the_personality(wc):
    w, c, _ = wc
    c["traits"], c["personality_traits"] = ["loyal", "self_destructive"], ["moody"]
    PP.track(c, w)
    assert c["traits"] == ["loyal"] and c["personality_traits"] == []
    assert any("self_destructive" in (e.get("removed") or []) for e in c["trait_log"])
    n = len(c["trait_log"])
    PP.track(c, w)
    assert len(c["trait_log"]) == n


def test_the_directors_own_traits_for_a_state_and_what_the_ai_is_told(wc):
    from llm import talk_script
    w, c, r = wc
    c["mood_traits"] = {"sad": ["sarcastic"]}
    _in(c, w, level=70)
    assert "sarcastic" in c["dynamic_traits"]
    said = "\n".join(PP.prompt_lines(c) + talk_script.person(c, w, r))
    assert "sarcastic" in said and "a drink too many" in said and "self_destructive" not in said and "self destructive" not in said
    v = {s["id"]: s for s in PP.read(c, w)["states"]}
    assert v["sad"]["in"] and v["sad"]["severity"] == 60 and v["sad"]["made_of"][0]["what"] == "self pity" and not v["furious"]["in"]
