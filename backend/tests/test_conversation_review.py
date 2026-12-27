"""Verdicts on conversations and single lines (systems/conversation_review.py), and teaching all sims
(systems/mind_review.py). Run: python -m pytest -q tests/test_conversation_review.py"""
import copy
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

from house_world import make_world                             # noqa: E402
from systems.schema_defaults import ensure_world_defaults      # noqa: E402
from systems import conversation_archive as CA                 # noqa: E402
from systems import conversation_motivation as CM              # noqa: E402
from systems import conversation_review as CR                  # noqa: E402
from systems import mind_review as MR                          # noqa: E402
from systems import personal_rules as PR                       # noqa: E402
from brain import intentions as BI                             # noqa: E402
from brain.memory import store_memory                          # noqa: E402

T = 500000
OLD = "I would be most grateful for your assistance."


@pytest.fixture
def wab():
    w = make_world()
    w["tick"] = T
    ensure_world_defaults(w)
    BI.set_current_tick(T)
    MR.use_world(w)
    a, b = w["characters"]["joseph"], w["characters"]["robert"]
    for c in (a, b):
        c.update(age=40, memories=[], social_intentions=[], active_intentions=[], conversation_log=[], notable_stories=[],
                 speech_log=[])
    conv = {"id": "conv_x", "participants": ["joseph", "robert"], "active": False, "started_at": T - 100, "last_update": T - 50,
            "medium": "in_person", "subject": "the fence", "end_reason": "finished",
            "history": [{"tick": T - 100, "speaker": "joseph", "utterance": "Robert, the fence is down again."},
                        {"tick": T - 90, "speaker": "robert", "utterance": "Is it?"},
                        {"tick": T - 80, "speaker": "joseph", "utterance": OLD}],
            "plan": {"speaker": {"id": "joseph", "intention": "ask_for_help", "subject": "The fence", "reason": "it blew down"},
                     "listener": {"id": "robert", "intention": "catch_up", "default": True}, "topic": {"subject": "the fence"},
                     "closed": True}}
    a["speech_log"].append({"tick": T - 80, "utterance": OLD})
    store_memory(a, "Talked with Robert about the fence.", tags=["conversation"], kind="conversation", tick=T, conv_id="conv_x")
    store_memory(b, f'Talked with Joseph. Joseph said: "{OLD}"', tags=["conversation"], kind="conversation", tick=T, conv_id="conv_x")
    store_memory(b, "The roof leaks.", tags=["house"], tick=T)
    CA.archive(w, conv)
    assert "conv_x" in w["conversation_archive"]
    # as after a save and a load: nobody's copy is the same object
    w["conversation_archive"] = copy.deepcopy(w["conversation_archive"])
    for c in (a, b):
        c["conversation_log"] = copy.deepcopy(c["conversation_log"])
    return w, a, b


def _said(w):
    return [[x["utterance"] for x in l] for l in CR._line_lists(w, "conv_x")]


def test_line_replaced_everywhere_and_back(wab):
    w, a, b = wab
    r = CR.change_line(w, "conv_x", T - 80, "joseph", OLD, better="Give us a hand, will you?", comment="far too posh")
    assert len(_said(w)) == 3 and all(l[2] == "Give us a hand, will you?" for l in _said(w))
    assert a["speech_log"][0]["utterance"] == "Give us a hand, will you?"
    assert OLD not in str(b["memories"]) and "Give us a hand" in str(b["memories"])
    n = PR._notes_waiting(a)
    assert len(n) == 1 and n[0]["suggestion"] == "Give us a hand, will you?" and not PR._notes_waiting(b)
    assert "far too posh" in CR.correction_lines(a)[0] and not CR.correction_lines(b)
    MR.undo(MR.owner_of(w, r["id"]), w, r["id"])
    assert all(l[2] == OLD for l in _said(w)) and OLD in str(b["memories"]) and not CR.correction_lines(a)
    assert a["speech_log"][0]["utterance"] == OLD and not PR._notes_waiting(a)


def test_line_removed_without_a_reason_still_teaches(wab):
    w, a, b = wab
    r = CR.change_line(w, "conv_x", T - 80, "joseph", OLD)
    assert all(len(l) == 2 for l in _said(w)) and not a["speech_log"]
    assert OLD in CR.correction_lines(a)[0] and len(PR._notes_waiting(a)) == 1
    with pytest.raises(LookupError):
        CR.change_line(w, "conv_x", T - 80, "joseph", OLD)
    MR.undo(a, w, r["id"])
    assert all([x for x in l][2] == OLD for l in _said(w))


def test_the_writer_of_conversations_is_told(wab):
    from llm.talk_script import _prompt, build_request
    w, a, b = wab
    CR.change_line(w, "conv_x", T - 80, "joseph", OLD, better="Give us a hand, will you?")
    PR.add(a, w, "I never talk about money")
    a["character_summary"] = {"text": "A gruff man with a soft heart."}
    MR.add_lesson(MR.shared(w), w, "x", "nobody asks a neighbour the same thing twice in an hour", "Joseph")
    MR.add_lesson(b, w, "y", "only for robert", "Robert")
    p = _prompt(build_request(w, a, b, "in_person"))
    for s in ("Give us a hand, will you?", "I never talk about money", "gruff man", "the same thing twice"):
        assert s in p, s
    assert "only for robert" not in p                           # a's to go by: a starts it
    assert "only for robert" in _prompt(build_request(w, b, a, "in_person"))
    from brain.context_builder import _sec_identity
    assert "the same thing twice" in str(_sec_identity(b, w)) and "only for robert" in str(_sec_identity(b, w))
    assert "Give us a hand" in str(_sec_identity(a, w)) and "Give us a hand" not in str(_sec_identity(b, w))


def test_conversation_gone_and_everyone_taught(wab):
    w, a, b = wab
    CM.raise_intention(b, w, "ask_for_help", "joseph", 0.8, "x", subject="The roof")
    with pytest.raises(ValueError):
        CR.invalidate(w, "conv_x", "  ")
    assert "conv_x" in w["conversation_archive"]
    r = CR.invalidate(w, "conv_x", "they fixed the fence yesterday", never=True)
    assert "conv_x" not in w["conversation_archive"] and not a["conversation_log"] and not b["conversation_log"]
    assert not a["memories"] and [m["text"] for m in b["memories"]] == ["The roof leaks."]
    assert "fixed the fence" in w["mind_shared"]["lessons"][0]["text"] and not a.get("mind_lessons")
    # nobody asks anyone for help with the fence again; the roof is another matter
    assert CM.raise_intention(b, w, "ask_for_help", "kathleen", 0.8, "x", subject="the fence") is None
    assert CM.raise_intention(b, w, "ask_for_help", "kathleen", 0.8, "x", subject="The roof")
    assert [x["id"] for x in MR._reviews_shown(b, w)] == [r["id"]] and MR.owner_of(w, r["id"]) is a
    MR.undo(a, w, r["id"])
    assert "conv_x" in w["conversation_archive"] and a["conversation_log"][0]["with"][0]["id"] == "robert"
    assert len(a["memories"]) == 1 and len(b["memories"]) == 2 and not w["mind_shared"]["lessons"]
    assert CM.raise_intention(a, w, "ask_for_help", "kathleen", 0.8, "x", subject="the fence")


def test_conversation_teaching_only_the_one_who_started_it(wab):
    w, a, b = wab
    r = CR.invalidate(w, "conv_x", "he'd never ask", teach_all=False, never=True)
    assert not MR.shared(w)["lessons"] and "never ask" in a["mind_lessons"][0]["text"] and not b.get("mind_lessons")
    assert CM.raise_intention(a, w, "ask_for_help", "robert", 0.8, "x", subject="the fence") is None
    assert CM.raise_intention(b, w, "ask_for_help", "joseph", 0.8, "x", subject="the fence")
    MR.undo(a, w, r["id"])
    assert not a["mind_lessons"] and not a["mind_blocks"]


def test_a_conversation_that_was_a_bug_teaches_nobody(wab):
    w, a, b = wab
    CR.invalidate(w, "conv_x", "he was asleep", reason="broken_logic", teach_all=True)
    assert not MR.shared(w)["lessons"] and not a.get("mind_lessons") and MR.bugs(w)[0]["comment"] == "he was asleep"


def test_the_subject_may_come_up_again_unless_told_never(wab):
    w, a, b = wab
    CR.invalidate(w, "conv_x", "bad timing")
    assert not a.get("mind_blocks") and not MR.shared(w)["mind_blocks"]
    assert CM.raise_intention(a, w, "ask_for_help", "robert", 0.8, "x", subject="the fence")


def test_one_still_going_on_is_ended(wab):
    w, a, b = wab
    w.setdefault("conversations", {})["conv_y"] = {
        "id": "conv_y", "participants": ["joseph", "robert"], "active": True, "started_at": T, "medium": "in_person",
        "history": [{"tick": T, "speaker": "joseph", "utterance": "Oi."}, {"tick": T, "speaker": "robert", "utterance": "What?"}]}
    assert [x["key"] for x in CR.view(a, w)] == ["conv_y", "conv_x"]
    CR.invalidate(w, "conv_y", "no reason to")
    assert not w["conversations"]["conv_y"]["active"] and "conv_y" not in w["conversation_archive"]
    assert [x["key"] for x in CR.view(a, w)] == ["conv_x"]


def test_teach_all_on_intentions_rankings_and_memories(wab):
    w, a, b = wab
    for c in (a, b):
        BI.add_intention(c, {"type": "paint", "category": "leisure", "priority": 50})
        BI.add_intention(c, {"type": "read_book", "category": "leisure", "priority": 40})
    r = MR.review(a, w, "intention", "paint|", "disapprove", reason="repetitive", comment="nobody paints at night",
                  ranking=["read_book|", "paint|"], teach_all=True, when="never")
    assert MR.bias(b, "intention", "read_book") > 0 and not a.get("mind_bias") and not a.get("mind_lessons")
    b["active_intentions"] = []
    BI.add_intention(b, {"type": "paint", "category": "leisure", "priority": 50})
    assert not b["active_intentions"]
    assert "nobody paints at night" in MR.lesson_lines(b, w)[0]
    v = MR.view(b, w)
    assert v["blocks"][0]["all"] and v["lessons"][0]["all"]
    MR.undo(a, w, r["id"])
    assert MR.bias(b, "intention", "read_book") == 0 and not MR.lesson_lines(b, w)
    BI.add_intention(b, {"type": "paint", "category": "leisure", "priority": 50})
    assert b["active_intentions"]
    m = store_memory(a, "The kettle is whistling a strange tune", tags=["thought"], tick=T)
    MR.review(a, w, "memory", m["id"], "disapprove", teach_all=True)
    assert store_memory(b, "The kettle is whistling a strange tune", tags=["thought"], tick=T)["filtered"]


def test_not_teaching_all_stays_with_the_one(wab):
    w, a, b = wab
    for c in (a, b):
        BI.add_intention(c, {"type": "paint", "category": "leisure", "priority": 50})
    MR.review(a, w, "intention", "paint|", "disapprove", reason="out_of_character", comment="hates it", when="never")
    BI.add_intention(b, {"type": "paint", "category": "leisure", "priority": 50})
    assert b["active_intentions"] and MR.bias(b, "intention", "paint") == 0 and a["mind_lessons"] and not b.get("mind_lessons")
    r = MR.review(b, w, "intention", "paint|", "disapprove", reason="broken_logic", teach_all=True)
    assert not r["all"] and not MR.shared(w)["mind_blocks"]


def test_view(wab):
    import json
    w, a, b = wab
    v = CR.view(b, w)
    json.dumps(v)
    assert v[0]["with"] == [a["name"]] and v[0]["started_by"] == a["name"] and len(v[0]["lines"]) == 3
    assert any("ask for help about The fence -- it blew down" in x["v"] for x in v[0]["why"])
