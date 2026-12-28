"""How anything is perceived (systems/impressions.py, llm/impressions.py). Run: python -m pytest -q tests/test_impressions.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

from test_self_pity import DEFS, wc                            # noqa: E402,F401
from llm import impressions as LI                              # noqa: E402
from systems import bg_llm, impressions as IM, meters as M     # noqa: E402

H = 3600
TALK = [{"speaker": x, "utterance": u} for x, u in (("robert", "You never do anything around here."), ("joseph", "I cooked yesterday."),
                                                    ("robert", "You call that cooking?"))]


@pytest.fixture
def ai(monkeypatch):
    asked, answer = [], {"impressions": ["insulting"], "why": "He put me down.", "pattern": None}
    monkeypatch.setattr(bg_llm, "submit", lambda key, fn, p, cid: asked.append((key, p, cid)) or True)
    monkeypatch.setattr(bg_llm, "is_pending", lambda key: any(k == key for k, _, _ in asked))
    monkeypatch.setattr(bg_llm, "take", lambda key: (any(k == key for k, _, _ in asked), dict(answer)))
    return asked, answer


def _two(wc):
    w, c, r = wc
    for x in (c, r):
        x["age"] = 35
    return w, c, r


def _serve(w):
    IM.service(w)                                                # asks
    IM.service(w)                                                # and takes the answer


def test_every_template_moves_meters_that_exist():
    imp, known = DEFS["impression_templates"], set(M.meters())
    for t in imp.values():
        assert set(t["meters"]) | set(t["meters_witnessed"]) <= known and t["description"]
    assert all(set(e["impressions"]) <= set(imp) for e in DEFS["event_templates"].values())
    from systems.activities import ACTIVITIES
    assert all(a in DEFS["activity_templates"] for a in ACTIVITIES)
    assert all(set(a["meters"]) <= known for a in DEFS["activity_templates"].values())
    for i in ("exciting", "insulting", "compliment", "aggression", "intimidation", "flirting", "eroticism", "humorous", "generous", "greedy",
              "selfish", "kindness", "mean", "humiliation", "ridicule", "fun", "boring"):
        assert i in imp


def test_each_of_them_judges_the_whole_conversation(wc, ai):
    w, c, r = _two(wc)
    IM.talked(w, {"id": "k1"}, TALK, ["joseph", "robert"])
    _serve(w)
    asked, _ = ai
    assert sorted(cid for _, _, cid in asked) == ["joseph", "robert"]
    p = next(p for _, p, cid in asked if cid == "joseph")
    text = LI.prompt(p)
    assert "You call that cooking?" in text and "I cooked yesterday." in text and "- insulting:" in text and "- triumph:" not in text
    assert M.level(c, "anger", w) == pytest.approx(12, abs=.1) and M.level(c, "embarrassment", w) == 14
    assert c["impressions"]["robert"]["log"][0]["ids"] == ["insulting"] and "_judging" not in c
    assert "insulting" in IM.says(c, r, w) and IM.view(c, w)[0]["log"][0]["why"] == "He put me down."


def test_a_conversation_carried_on_is_judged_once(wc, ai):
    w, c, _ = _two(wc)
    IM.talked(w, {"id": "k1"}, TALK[:2], ["joseph", "robert"])
    w["tick"] += 5
    IM.talked(w, {"id": "k1"}, TALK, ["joseph", "robert"])
    assert len(c["_judging"]) == 1 and "You call that" in c["_judging"][0]["what"]


def test_nothing_romantic_with_the_young_or_with_relatives(wc):
    w, c, r = _two(wc)
    assert {"flirting", "eroticism"} <= set(IM.choices(w, c, r))
    r["age"] = 16
    for a, b in ((c, r), (r, c)):
        assert not {"flirting", "eroticism", "unwelcome_advance"} & set(IM.choices(w, a, b))
    got = {"impressions": ["flirting"], "why": "x"}
    assert IM.apply(c, r, w, got, {"tick": 1, "how": "witnessed", "of": "x"}) == []
    r["age"] = 35
    c["relationships"] = {"robert": {"kinship": "brother"}}
    assert "flirting" not in IM.choices(w, c, r)


def test_what_they_see_is_judged_together_and_once_a_day(wc, ai):
    w, c, r = _two(wc)
    r["activity"] = {"type": "take_shower"}
    IM.saw(c, w, r)
    r["activity"] = {"type": "no_such_thing"}
    IM.saw(c, w, r)
    assert not c.get("_to_judge")                                # nothing to have an impression of
    for what in ("clean_house", "clean_house", "jog"):
        r["activity"] = {"type": what}
        IM.saw(c, w, r)
    assert len(c["_to_judge"]["robert"]) == 2
    M.refresh(c, w)
    assert not c.get("_judging")
    w["tick"] += IM.WAIT_S
    M.refresh(c, w)
    ai[1].update(impressions=["aggression"])
    stress = c["stress"] = 10
    c["_stress_seen"] = 10
    _serve(w)
    assert c["impressions"]["robert"]["log"][0]["how"] == "witnessed" and "_to_judge" not in c
    assert c["stress"] == pytest.approx(stress + 6)              # seen, not aimed at them
    r["activity"] = {"type": "jog"}
    IM.saw(c, w, r)
    assert not c.get("_to_judge")
    w["tick"] += 24 * H
    IM.saw(c, w, r)
    assert c["_to_judge"]


def test_what_they_overhear_about_themselves(wc, ai):
    import copy
    w, c, r = _two(wc)
    a = w["characters"]["ann"] = {**copy.deepcopy(r), "id": "ann", "name": "Ann Lee"}
    c["name"] = "Joseph Hill"
    w["conversations"] = {"k2": {"id": "k2", "active": True, "participants": ["robert", "ann"]}}
    for i, (who, line) in enumerate(((r, "Have you met Joseph?"), (a, "No."), (r, "Joseph's a lazy one."), (r, "Joseph's a lazy one."))):
        for _ in range(3):                                       # the same words are in the air for a while
            IM.heard(c, w, who, {"utterance": line, "tick": min(i, 2), "target": "x"}, 0.9)
    IM.heard(c, w, r, {"utterance": "too faint", "tick": 9}, 0.2)
    assert len(c["_overheard"]["k2"]["lines"]) == 3
    IM.talked(w, w["conversations"]["k2"], [{"speaker": "robert", "utterance": "a"}, {"speaker": "ann", "utterance": "b"}], ["robert", "ann"])
    assert c["_judging"][0]["how"] == "about_me" and c["_judging"][0]["other"] == "robert" and "_overheard" not in c


def test_the_answer_must_be_from_the_list():
    ch = {"mean": "", "ordinary": "", "fun": "", "rude": "", "kindness": ""}
    assert LI.clean({"impressions": ["Mean", "nonsense", "ordinary"], "why": "null"}, ch) == {"impressions": ["mean"], "why": None, "pattern": None}
    assert LI.clean({"impressions": "fun"}, ch)["impressions"] == ["fun"]
    assert LI.clean({"impressions": ["nonsense"]}, ch) is None and LI.clean([], ch) is None
    assert len(LI.clean({"impressions": ["mean", "fun", "rude", "kindness"]}, ch)["impressions"]) == 3


def test_no_answer_leaves_no_impression(wc, ai, monkeypatch):
    w, c, _ = _two(wc)
    monkeypatch.setattr(bg_llm, "take", lambda key: (True, None))
    IM.talked(w, {"id": "k1"}, TALK, ["joseph", "robert"])
    for _ in range(3):
        IM.service(w)
    assert not c.get("_judging") and not c.get("impressions")


def test_what_an_activity_does_is_on_its_template(wc):
    from core import event_bus
    w, c, _ = _two(wc)
    c["stress"] = c["_stress_seen"] = 50
    event_bus.emit("activity_finished", {"character_id": "joseph", "activity_type": "meditate"})
    event_bus.flush(w)
    assert c["stress"] == 38
    M.did(c, w, "do_hobby", hobby="guitar")
    assert M.level(c, "joy", w) == DEFS["activity_templates"]["hobby_guitar"]["meters"]["joy"]
