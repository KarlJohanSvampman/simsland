"""The director's verdicts on what is in a character's mind (systems/mind_review.py, api/mind_review.py) and the
character summary (systems/character_summary.py). Run: python -m pytest -q tests/test_mind_review.py"""
import contextlib
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

from house_world import make_world                             # noqa: E402
from systems.schema_defaults import ensure_world_defaults      # noqa: E402
from systems import mind_review as MR                          # noqa: E402
from systems import conversation_motivation as CM              # noqa: E402
from systems import character_summary as CS                    # noqa: E402
from systems import personality_profile as PP                  # noqa: E402
from brain import intentions as BI                             # noqa: E402
from brain.memory import store_memory                          # noqa: E402

T = 500000


@pytest.fixture
def wc():
    w = make_world()
    w["tick"] = T
    ensure_world_defaults(w)
    BI.set_current_tick(T)
    c = w["characters"]["joseph"]
    c.update(age=40, active_intentions=[], social_intentions=[], memories=[], notable_stories=[], traits=["loyal"],
             personality_traits=[])
    c.pop("_intention_suppressed", None)
    return w, c


def _want(c, t, p=50, cat="leisure", **k):
    BI.add_intention(c, {"type": t, "category": cat, "priority": p, "reason": "bored", **k})


def test_intention_goes_stays_away_and_can_be_put_back(wc):
    w, c = wc
    _want(c, "paint")
    assert "test_mind_review.py" in c["active_intentions"][0]["_from"]
    r = MR.review(c, w, "intention", "paint|", "disapprove", reason="out_of_character", comment="he hates painting",
                  when="never")
    assert not c["active_intentions"]
    _want(c, "paint")
    assert not c["active_intentions"] and c["mind_blocks"][0]["hits"] == 1
    _want(c, "read_book")                                       # only that one
    assert [i["type"] for i in c["active_intentions"]] == ["read_book"]
    assert "Never: paint -- he hates painting" in c["mind_lessons"][0]["text"] and not c.get("mind_bias")
    assert MR.undo(c, w, r["id"]) and MR.undo(c, w, r["id"]) is None
    assert {i["type"] for i in c["active_intentions"]} == {"read_book", "paint"} and not c["mind_blocks"]
    assert not c["mind_lessons"]


def test_nothing_chosen_is_only_this_once(wc):
    w, c = wc
    _want(c, "paint")
    MR.review(c, w, "intention", "paint|", "disapprove", reason="repetitive")
    assert not c["active_intentions"] and not c.get("mind_blocks") and not c.get("mind_lessons")
    _want(c, "paint")
    assert c["active_intentions"]


def test_only_in_certain_circumstances(wc):
    w, c = wc
    w["calendar"] = {"hour": 23, "weekday": "Monday"}
    for o in w["characters"].values():
        o["room_id"] = None
    c["room_id"] = "starter_house_1:living_room_1"
    _want(c, "paint")
    MR.review(c, w, "intention", "paint|", "disapprove", circumstances=["time:evening", "time:night", "company:robert"],
              condition="they just argued", comment="Robert is trying to sleep")
    text = c["mind_lessons"][0]["text"]
    assert text.startswith("Not when it's evening or it's night, and Robert is there, and they just argued: paint"), text
    _want(c, "paint")
    assert c["active_intentions"]                               # at night, but Robert isn't there
    w["characters"]["robert"]["room_id"] = c["room_id"]
    MR.enforce(w)
    assert not c["active_intentions"]                           # he came in: it goes
    _want(c, "paint")
    assert not c["active_intentions"]
    w["calendar"]["hour"] = 10
    w["tick"] += 30 * 24 * 3600
    _want(c, "paint")
    assert c["active_intentions"]                               # by day it's fine
    w["calendar"]["hour"] = 20
    MR.enforce(w)
    assert not c["active_intentions"]                           # a month later, and it still holds in the evening
    v = MR.view(c, w)
    assert v["blocks"][0]["not_when"] == "it's evening or it's night, and Robert is there"
    assert {o["id"] for o in v["circumstances"] if o["now"]} >= {"time:evening", "day:weekday", "company:robert"}
    with pytest.raises(ValueError):
        MR.review(c, w, "memory", "x", "disapprove", when="tomorrow")


def test_a_body_need_is_never_kept_away(wc):
    w, c = wc
    _want(c, "use_toilet", 97, "survival")
    r = MR.review(c, w, "intention", "use_toilet|", "disapprove", reason="out_of_character", when="never")
    assert r["comes_back"] and not c.get("mind_blocks") and not r["bias"]
    _want(c, "use_toilet", 97, "survival")
    assert c["active_intentions"]


def test_ranking_changes_what_wins(wc):
    from brain.situations.scoring import score_situation
    w, c = wc
    _want(c, "paint", 60)
    _want(c, "read_book", 50)
    _want(c, "use_toilet", 97, "survival")
    book = next(i for i in c["active_intentions"] if i["type"] == "read_book")
    before = score_situation(book, "read_book", c, w, T)[0]
    r = MR.review(c, w, "intention", "paint|", "approve", ranking=["read_book|", "paint|", "use_toilet|"])
    after, parts = score_situation(book, "read_book", c, w, T)
    assert after > before and parts["director"] > 0 and MR.bias(c, "intention", "paint") <= 0
    assert MR.bias(c, "intention", "use_toilet") == 0           # needs aren't ranked away
    MR.undo(c, w, r["id"])
    assert score_situation(book, "read_book", c, w, T)[0] == before
    for _ in range(20):
        MR.review(c, w, "intention", "paint|", "approve", ranking=["read_book|", "paint|", "use_toilet|"])
    assert abs(MR.bias(c, "intention", "read_book")) <= MR.BIAS_CAP


def test_topic_removed_and_the_better_one_raised(wc):
    w, c = wc
    CM.raise_intention(c, w, "gossip", "robert", 0.9, "heard something", subject="The neighbours")
    r = MR.review(c, w, "topic", "gossip|robert", "disapprove", when="never", better="ask_for_help|robert")
    assert [i["intention"] for i in c["social_intentions"]] == ["ask_for_help"]
    assert CM.raise_intention(c, w, "gossip", "robert", 0.9, "again", subject="The neighbours") is None
    assert CM.raise_intention(c, w, "gossip", "robert", 0.9, "new", subject="Something else")
    CM.drop(c, "gossip", "robert")
    MR.undo(c, w, r["id"])
    assert [i["intention"] for i in c["social_intentions"]] == ["gossip"]


def test_grown_up_topics_only_between_adults(wc):
    w, c = wc
    CM.raise_intention(c, w, "catch_up", "robert", 0.5, "x")
    keys = lambda: {o["key"] for o in MR.options_for(c, w, "topic", "catch_up|robert")}  # noqa: E731
    w["characters"]["robert"]["age"] = 40
    assert "flirt|robert" in keys()
    w["characters"]["robert"]["age"] = 15
    assert not {"flirt|robert", "relationship_talk|robert"} & keys()
    MR.review(c, w, "topic", "catch_up|robert", "disapprove", better="flirt|robert")
    assert not any(i["intention"] == "flirt" for i in c["social_intentions"])


def test_memory_and_its_like(wc):
    w, c = wc
    a = store_memory(c, "I wanted to paint but there's no brush at home", tags=["missing_item"], tick=T)
    b = store_memory(c, "I wanted to paint but there's no canvas at home", tags=["missing_item"], tick=T)
    keep = store_memory(c, "Robert told me about his new job at the docks", tags=["conversation"], tick=T)
    assert len(MR.memories_like(c, a)) == 1
    r = MR.review(c, w, "memory", a["id"], "disapprove", reason="repetitive", also_existing=True,
                  better="I ought to buy painting things")
    texts = [m["text"] for m in c["memories"]]
    assert keep["text"] in texts and b["text"] not in texts and "I ought to buy painting things" in texts
    got = store_memory(c, "I wanted to paint but there's no brushes at home", tags=["missing_item"], tick=T)
    assert got["filtered"] and got not in c["memories"] and got["id"]
    MR.undo(c, w, r["id"])
    texts = [m["text"] for m in c["memories"]]
    assert a["text"] in texts and b["text"] in texts and "I ought to buy painting things" not in texts
    assert "filtered" not in store_memory(c, "I wanted to paint but there's no brushes at home", tags=["missing_item"], tick=T)


def test_memory_scopes(wc):
    w, c = wc
    a = store_memory(c, "The window was open again tonight", tags=["thought"], tick=T)
    MR.review(c, w, "memory", a["id"], "disapprove", scope="one")
    assert not c.get("mind_blocks")
    a = store_memory(c, "The window was open again tonight", tags=["thought"], tick=T)
    MR.review(c, w, "memory", a["id"], "disapprove", scope="tag", tag="thought")
    assert store_memory(c, "Completely different words here", tags=["thought"], tick=T)["filtered"]
    assert "filtered" not in store_memory(c, "Completely different words here", tags=["food"], tick=T)


def test_a_bug_teaches_the_character_nothing(wc):
    from systems import personal_rules as PR
    w, c = wc
    _want(c, "paint")
    _want(c, "read_book")
    MR.review(c, w, "intention", "paint|", "disapprove", reason="broken_logic", comment="he is asleep",
              ranking=["read_book|", "paint|"])
    assert not c.get("mind_lessons") and not c.get("mind_bias")
    b = MR.bugs(w)
    assert len(b) == 1 and b[0]["name"] == c["name"] and "test_mind_review" in b[0]["raised_from"]
    r = MR.review(c, w, "intention", "read_book|", "disapprove", reason="out_of_character", comment="he can't sit still",
                  better="go for a run")
    assert not PR._notes_waiting(c)                             # told to him in the director's own words instead
    assert r["id"] == c["mind_lessons"][0]["review_id"] and "better: go for a run" in MR.lesson_lines(c, w)[0]


def test_wrong_arguments(wc):
    w, c = wc
    with pytest.raises(LookupError):
        MR.review(c, w, "intention", "nope|", "disapprove")
    _want(c, "paint")
    for bad in ({"kind": "x"}, {"verdict": "x"}, {"reason": "x"}, {"scope": "x"}):
        with pytest.raises(ValueError):
            MR.review(c, w, **{"kind": "intention", "key": "paint|", "verdict": "disapprove", **bad})
    assert c["active_intentions"]


def test_api(wc, monkeypatch):
    import json
    import types
    fake = types.SimpleNamespace(load_world=None, save_world=None, world_lock=None, read_world=None)
    if "db" not in sys.modules:                                  # no database in a test run
        monkeypatch.setitem(sys.modules, "db", fake)
    import api.mind_review as A
    w, c = wc
    monkeypatch.setattr(A, "load_world", lambda sim_id="default": w)
    monkeypatch.setattr(A, "world_lock", contextlib.nullcontext)
    monkeypatch.setattr(A, "_save", lambda *a: None)
    _want(c, "paint")
    store_memory(c, "Saw joseph paint the fence", tick=T)
    CM.raise_intention(c, w, "catch_up", "robert", 0.5, "it's been a while")
    v = A.get_mind("joseph")
    json.dumps(v)
    assert v["intentions"][0]["key"] == "paint|" and v["memories"] and v["topics"][0]["options"]
    assert {"Because", "Code"} <= {x["k"] for x in v["intentions"][0]["why"]}
    v = A.give_review("joseph", A.ReviewIn(kind="intention", key="paint|", verdict="disapprove", reason="broken_logic", when="never"))
    assert not v["intentions"] and v["blocks"] and len(A.bugs()["bugs"]) == 1 and len(A.export()["reviews"]) == 1
    v = A.undo_review("joseph", v["review"])
    assert v["intentions"] and not v["blocks"] and not A.bugs()["bugs"]


def test_summary(wc):
    w, c = wc
    c.update(traits=["loyal", "short_tempered", "night_owl"], occupation="electrician", gender="male",
             trait_notes={"night_owl": "Comes alive after midnight."})
    s = CS.read(c, w)
    assert not s["saved"] and "electrician" in s["compiled"] and "He comes alive after midnight." in s["compiled"]
    assert not CS.prompt_lines(c)
    PP.update(c, w, {"summary": "A gruff man with a soft heart."})
    assert "gruff man" in CS.prompt_lines(c)[0]
    from brain.context_builder import _sec_identity
    assert "gruff man" in str(_sec_identity(c, w))
    PP.update(c, w, {"traits": ["loyal"], "trait_notes": {"night_owl": "x"}})
    s = CS.read(c, w)
    assert s["removed"] == ["short_tempered", "night_owl"] and not c["trait_notes"]
    PP.update(c, w, {"summary": ""})
    assert not CS.prompt_lines(c)


def test_no_sexual_traits_under_18(wc):
    w, c = wc
    c.update(age=9, traits=["cheerful", "flirtatious"], personality_traits=["sexually_insecure", "loyal"])
    text = CS.compile_text(c, w).lower()
    assert "sexual" not in text and "flirt" not in text
    PP.track(c, w)
    assert c["traits"] == ["cheerful"] and c["personality_traits"] == ["loyal"]
    n = len(c["trait_log"])
    c["personality_traits"].append("sexually_insecure")
    PP.track(c, w)
    assert c["personality_traits"] == ["loyal"] and len(c["trait_log"]) == n
    v = PP.update(c, w, {"traits": ["cheerful", "high_libido"]})
    assert v["traits"] == ["cheerful"] and "high_libido" not in v["trait_info"] and "loyal" in v["trait_info"]
    c.update(age=30, traits=["high_libido"])
    PP.track(c, w)
    assert c["traits"] == ["high_libido"]


def _outlet(w, c, frustration=0.8):
    from systems import lt_needs as LT
    c["lt_needs"] = {"creative": {"points": 50, "frustration": frustration, "last_satisfied_tick": 1, "week_count": 0, "phase_offset_ticks": 0}}
    LT.generate_lt_need_intentions(c, w)
    return LT


def test_the_need_stays_and_only_a_way_of_meeting_it_goes(wc):
    w, c = wc
    LT = _outlet(w, c)
    i = MR.view(c, w)["intentions"][0]
    assert i["key"] == "creative_outlet|" and [x["id"] for x in i["need"]["ways"]][:3] == ["listen_to_music", "play_instrument", "dance"]
    r = MR.review(c, w, "intention", "creative_outlet|", "disapprove", reason="out_of_character", comment="he has two left feet",
                  ways=["dance"], when="never")
    assert c["active_intentions"][0]["type"] == "creative_outlet"             # still there
    LT.satisfy_lt_need(c, "creative", w, via="dance")
    assert c["lt_needs"]["creative"]["frustration"] == 0.8                    # dancing does nothing for it ...
    LT.generate_lt_need_intentions(c, w)
    assert "Not by dancing" in c["active_intentions"][0]["reason"] and "playing an instrument" in c["active_intentions"][0]["reason"]
    assert "not this: dancing -- he has two left feet" in c["mind_lessons"][0]["text"]
    LT.satisfy_lt_need(w["characters"]["robert"], "creative", w, via="dance")
    LT.satisfy_lt_need(c, "creative", w, via="play_instrument")
    assert c["lt_needs"]["creative"]["frustration"] < 0.5                     # ... an instrument does
    LT = _outlet(w, c)
    with pytest.raises(ValueError):                                           # one way must be left
        MR.review(c, w, "intention", "creative_outlet|", "disapprove", when="never",
                  ways=[x["id"] for x in i["need"]["ways"] if x["id"] != "dance"])
    with pytest.raises(ValueError):
        MR.review(c, w, "intention", "creative_outlet|", "disapprove", ways=["dance"])     # when?
    MR.undo(c, w, r["id"])
    LT.satisfy_lt_need(c, "creative", w, via="dance")
    assert c["lt_needs"]["creative"]["frustration"] < 0.5


def test_a_way_out_only_at_night(wc):
    w, c = wc
    w["calendar"] = {"hour": 23, "weekday": "Monday"}
    LT = _outlet(w, c)
    MR.review(c, w, "intention", "creative_outlet|", "disapprove", ways=["play_instrument"], circumstances=["time:night"])
    LT.satisfy_lt_need(c, "creative", w, via="play_instrument")
    assert c["lt_needs"]["creative"]["frustration"] == 0.8
    w["calendar"]["hour"] = 15
    LT.satisfy_lt_need(c, "creative", w, via="play_instrument")
    assert c["lt_needs"]["creative"]["frustration"] < 0.5


def test_ways_to_get_food_and_a_body_need_is_met_all_the_same(wc):
    from brain.actionplans import runner as R
    from brain.actionplans import store
    w, c = wc
    _want(c, "eat_food", 80, "survival")
    v = MR.view(c, w)["intentions"][0]
    assert "order_takeout" in [x["id"] for x in v["need"]["ways"]]
    ids = [x["id"] for x in v["need"]["ways"]]
    first = dict(store.get(R._data(w), "intentions", "reduce_hunger"), scout_plan=None)
    att = lambda: {"tried": [], "trace": []}  # noqa: E731
    a = att()
    before = R._choose(c, w, a, first)
    MR.review(c, w, "intention", "eat_food|", "disapprove", ways=[before], when="never", teach_all=True)
    assert R._choose(c, w, att(), first) != before and c["active_intentions"]
    assert MR.view(w["characters"]["robert"], w)["blocks"][0]["way"] == before
    a = {"tried": [i for i in ids if i != before], "trace": []}
    assert R._choose(c, w, a, first) == before                                # nothing else left: they eat
