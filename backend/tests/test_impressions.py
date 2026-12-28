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
    got = IM.take_overheard(w, "k2", ["robert", "ann"])
    IM.give_back(w, "k2", got)                                   # picked up again within the minute
    got = IM.take_overheard(w, "k2", ["robert", "ann"])
    IM.talked(w, w["conversations"]["k2"], [{"speaker": "robert", "utterance": "a"}, {"speaker": "ann", "utterance": "b"}], ["robert", "ann"],
              overheard=got)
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


# ── beliefs ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _believes(w, c, *rules):
    w["definitions"]["belief_templates"] = {"b": {"name": "Some belief", "category": "religion", "impressions": list(rules)}}
    c["held_beliefs"] = ["b"]


def test_every_belief_rule_names_things_that_exist():
    for b, t in DEFS["belief_templates"].items():
        for r in t["impressions"]:
            assert set(r["impressions"]) <= set(DEFS["impression_templates"]) and set(r) <= {"about", "has", "tags", "impressions"}, b
            assert all(w in ("everyone", "household", "spouse", "children", "parents", "siblings", "family", "friends", "strangers") for w in r["about"])


@pytest.mark.parametrize("rule,ok", [
    ({}, True), ({"about": "everyone"}, True), ({"about": ["household"]}, True), ({"about": ["spouse", "children"]}, False),
    ({"has": {"sex": "male"}}, True), ({"has": {"gender": "female"}}, False), ({"has": {"skin_color": ["brown", "dark"]}}, True),
    ({"has": {"skin_tone": "different"}}, True), ({"has": {"skin_tone": "same"}}, False), ({"has": {"obesity": ["overweight", "obese"]}}, True),
    ({"has": {"trait": "sloppy"}}, True), ({"has": {"trait": "very_hairy"}}, True), ({"has": {"sexual_orientation": "gay"}}, True),
    ({"has": {"age": {"min": 60}}}, False), ({"has": {"job.title": "nurse"}}, True), ({"has": {"sex": "male", "trait": "lazy"}}, False),
    ({"tags": ["marriage"]}, True), ({"tags": ["money", "church"]}, False), ({"about": ["household"], "has": {"sex": "male"}, "tags": ["marriage"]}, True)])
def test_who_and_what_a_belief_is_about(wc, rule, ok):
    from systems import belief_bias as BB
    w, c, r = _two(wc)
    c["household_id"] = r["household_id"] = "h"
    c.update(skin_tone="fair")
    r.update(sex="male", skin_tone="brown", traits=["sloppy"], physical_traits=["very_hairy"], sexual_orientation="gay", job={"title": "Nurse"},
             body_composition={"body_fat_level": 0.8})
    _believes(w, c, {**rule, "impressions": {"rude": 50}})
    assert bool(BB.leanings(c, r, w, ["same-sex marriage", "friendly"])) is ok


def test_what_does_not_show_counts_only_once_they_know_them(wc):
    from systems import belief_bias as BB
    w, c, r = _two(wc)
    c["household_id"], r["household_id"], r["sexual_orientation"] = "h1", "h2", "gay"
    c["relationships"] = {}
    _believes(w, c, {"has": {"sexual_orientation": "gay"}, "impressions": {"awkward": 50}})
    assert not BB.leanings(c, r, w)
    c["relationships"] = {"robert": {"familiarity": 60}}
    assert BB.leanings(c, r, w)


def test_children_and_parents_are_the_right_way_round(wc):
    from systems import belief_bias as BB
    w, c, r = _two(wc)
    c["relationships"] = {"robert": {"kinship": "parent"}}      # c is robert's parent
    assert BB.is_who(c, r, "children") and not BB.is_who(c, r, "parents") and IM._relation(c, r)[0] == "child"


def test_a_belief_is_put_to_the_ai_and_kept_with_the_memory(wc, ai):
    w, c, r = _two(wc)
    _believes(w, c, {"tags": ["housework"], "impressions": {"insulting": 80, "flirting": -50}})
    store = [{"text": "Talked with Robert.", "conv_id": "k1", "tick": 1, "importance": 0.3}]
    c["memories"] = store
    IM.talked(w, {"id": "k1"}, TALK, ["joseph", "robert"], tags=["housework"])
    _serve(w)
    p = next(p for _, p, cid in ai[0] if cid == "joseph")
    assert "Some belief: insulting (very likely), flirting (unlikely)" in LI.prompt(p)
    assert "Some belief" not in LI.prompt(next(p for _, p, cid in ai[0] if cid == "robert"))
    assert c["impressions"]["robert"]["log"][0]["beliefs"] == ["Some belief"]
    m = c["memories"][0]
    assert m["text"].startswith("Talked with Robert.") and "came across as insulting: He put me down." in m["text"]
    assert m["impressions"][0] == {"about": "robert", "ids": ["insulting"], "why": "He put me down.", "beliefs": ["Some belief"]}


def test_something_seen_leaves_a_memory_of_its_own_unless_ordinary(wc, ai):
    w, c, r = _two(wc)
    c["memories"] = []
    IM.evaluate(c, r, w, "witnessed", "- Joseph saw Robert: clean house", "saw Robert: clean house")
    ai[1].update(impressions=["ordinary"])
    _serve(w)
    assert c["memories"] == []
    w["tick"] += 60
    IM.evaluate(c, r, w, "witnessed", "- Joseph saw Robert: clean house", "saw Robert: clean house")
    ai[1].update(impressions=["responsible"], why="He keeps the place nice.")
    _serve(w)
    assert c["memories"][-1]["text"].startswith("I saw Robert: clean house. Robert came across as responsible")
    assert c["memories"][-1]["people"] == ["robert"]


def test_a_belief_makes_an_everyday_thing_worth_noticing(wc):
    w, c, r = _two(wc)
    r["activity"] = {"type": "eat_snack"}
    IM.saw(c, w, r)
    assert not c.get("_to_judge")
    _believes(w, c, {"tags": ["eat snack"], "has": {"sex": r.get("sex", "male")}, "impressions": {"careless": 60}})
    r["sex"] = r.get("sex", "male")
    IM.saw(c, w, r)
    assert c["_to_judge"]["robert"][0]["tags"][0] == "eat_snack"


def test_a_conversation_is_judged_after_it_has_been_read(wc, monkeypatch):
    from systems import conversation_archive as CA
    w, c, r = _two(wc)
    seen = []
    monkeypatch.setattr(IM, "talked", lambda w_, conv, lines, ps, tags=(), overheard=None: seen.append((conv["id"], list(tags))))
    CA._judge(w, {"id": "k1", "lines": TALK, "participants": ["joseph", "robert"]}, {"tags": ["housework"], "tone": "tense"})
    CA._judge(w, {"id": "k2", "lines": TALK, "participants": ["joseph", "robert"]}, None)
    assert seen[0][0] == "k1" and "housework" in seen[0][1] and "tense" in seen[0][1] and seen[1][0] == "k2"


def test_libido_is_a_meter_for_grown_ups_only(wc):
    from systems import libido as L
    w, c, r = _two(wc)
    c["libido_state"], r["libido_state"] = {"tension": 0.3}, {"tension": 0.3}
    assert M.level(c, "libido", w) == 30
    M.add(c, w, "libido", 20)
    assert M.level(c, "libido", w) == 50 and L.tension(c) == 0.5
    c["traits"] = ["high_libido"]
    M.add(c, w, "libido", 10)
    assert M.level(c, "libido", w) == 62 and L.wants_release(c)
    r["age"] = 16
    M.add(r, w, "libido", 50)
    M.refresh(r, w)
    assert M.level(r, "libido", w) == 1 and "libido" not in r["meter_levels"] and not any(m["id"] == "libido" for m in M.view(r, w))


# ── expectations and agreements ───────────────────────────────────────────────────────────────────────────────────────

def test_every_expectation_says_what_it_leaves_behind():
    for k, v in {**{k: x["impressions"] for k, x in DEFS["expectation_templates"].items()}, **DEFS["expectation_outcomes"]}.items():
        assert set(v) == {"self_met", "self_failed", "others_met", "others_failed"} and v["self_met"] and v["self_failed"], k
        assert all(set(x) <= set(DEFS["impression_templates"]) for x in v.values()), k


def test_failing_an_expectation_tells_on_both_and_only_once(wc):
    w, c, r = _two(wc)
    c["memories"], r["memories"] = [], []
    nd = {"template_id": "get_kids_to_school", "label": "Get the kids to school"}
    IM.lived_up(c, w, nd, False, ["robert"])
    assert M.level(c, "embarrassment", w) == 6 and "live up to it: Get the kids to school" in c["memories"][-1]["text"]
    log = r["impressions"]["joseph"]["log"]
    assert log[0]["ids"] == ["careless", "worrying"] and M.level(r, "anger", w) > 1 and "Joseph came across as careless" in r["memories"][-1]["text"]
    IM.lived_up(c, w, nd, False, ["robert"])
    assert len(log) == len(r["impressions"]["joseph"]["log"]) == 1


def test_living_up_to_an_agreement_counts_by_how_much_it_matters(wc):
    w, c, r = _two(wc)
    IM.lived_up(c, w, {"label": "take the bins out", "agreement": {"contract_id": "k1"}}, True, ["robert"], importance=3)
    joy = M.level(c, "joy", w)
    assert joy == 6 and r["impressions"]["joseph"]["log"][0]["ids"] == ["trustworthy", "responsible"]
    IM.lived_up(r, w, {"label": "cook", "agreement": {"contract_id": "k2"}}, True, ["joseph"], importance=5)
    assert M.level(r, "joy", w) == 10


def test_who_is_to_blame_is_blamed_not_themselves(wc):
    w, c, r = _two(wc)
    IM.lived_up(c, w, {"template_id": "family_dinner_together"}, False, blamed=["robert"])
    assert c["impressions"]["robert"]["log"][0]["ids"] == ["dismissive", "unreliable"] and "impressions" not in r


def test_a_missed_expectation_and_a_broken_agreement_go_through_it(wc):
    from social import contracts as K
    from systems import expectations as X
    w, c, r = _two(wc)
    nd = {"template_id": "make_dinner", "of_self": True, "missed_count": 1, "owed_to": ["robert"]}
    X._apply_miss_feedback(c, nd, w)
    assert r["impressions"]["joseph"]["log"][0]["ids"] == ["careless", "unreliable"]
    k = {"id": "k9", "parties": ["joseph", "robert"], "terms": [{"id": "t1", "party": "joseph", "commitment": "water the plants"}], "status": "active", "title": "Plants"}
    w["social_contracts"] = {"k9": k}
    K.record_violation(w, k, k["terms"][0], "joseph", observed_by=["robert"])
    assert r["impressions"]["joseph"]["log"][-1]["ids"] == ["unreliable", "selfish"]
    K.kept(w, k, "joseph")
    assert r["impressions"]["joseph"]["log"][-1]["ids"] == ["trustworthy", "responsible"]


# ── back from being away ──────────────────────────────────────────────────────────────────────────────────────────────

def test_the_summary_of_a_trip_is_judged(wc, ai):
    w, c, _ = _two(wc)
    c["memories"] = [{"text": "Had a long shift.", "story": {"id": "s1"}, "tick": 1}]
    c["offgrid_summaries"] = [{"id": "o1"}]
    _believes(w, c, {"tags": ["work"], "impressions": {"boring": 60}}, {"about": ["spouse"], "tags": ["work"], "impressions": {"mean": 60}},
              {"has": {"sex": "male"}, "tags": ["work"], "impressions": {"rude": 60}})
    IM.been_away(c, w, "work", "Work", "The boss yelled at me in front of everyone.", ["job"], "s1", "o1", ("hard_time_away", 1))
    ai[1].update(impressions=["strain", "humiliation", "bereavement"], why="I was yelled at.")
    _serve(w)
    text = LI.prompt(ai[0][0][1])
    assert "The boss yelled" in text and "- strain:" in text and "- bereavement:" not in text and "boring (likely)" in text
    assert "mean (" not in text and "rude (" not in text
    assert c["memories"][0]["text"] == "Had a long shift. It was strain and humiliation: I was yelled at."
    assert c["offgrid_summaries"][0]["impressions"]["ids"] == ["strain", "humiliation"] and M.level(c, "embarrassment", w) == 60


def test_without_an_answer_the_story_itself_says_how_it_was(wc, ai, monkeypatch):
    w, c, _ = _two(wc)
    c["stress"] = c["_stress_seen"] = 10
    monkeypatch.setattr(bg_llm, "take", lambda key: (True, None))
    IM.been_away(c, w, "work", "Work", "A day.", otherwise=("hard_time_away", 0.8))
    for _ in range(3):
        IM.service(w)
    assert c["stress"] == 18 and not c.get("_judging")
