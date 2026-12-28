"""Where they stand politically (systems/politics_personal.py). Run: python -m pytest -q tests/test_politics_personal.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

import sim_loop                                                # noqa: E402,F401
from test_self_pity import DEFS, wc                            # noqa: E402,F401
from llm import impressions as LI, politics_reader as PR, talk_script as TS  # noqa: E402
from systems import impressions as IM, news_habit as NH, politics_personal as PP, topic_lists as TL  # noqa: E402

INC, AREAS = DEFS["political_inclinations"], DEFS["political_areas"]


@pytest.fixture
def two(wc, monkeypatch):
    w, c, r = wc
    w["definitions"].update({k: DEFS[k] for k in ("conversation_categories", "conversation_rules", "belief_templates", "political_inclinations",
                                                  "political_areas", "politics_rules", "impression_templates")})
    for x in (c, r):
        x.update(topic_lists={}, excluded_topics={}, held_beliefs=[], worry_cases={}, politics={
            "conviction": {k: 0.0 for k in INC}, "areas": [], "log": []})
    c["politics"]["conviction"]["conservative"] = 20.0
    r["politics"]["conviction"]["socialist"] = 20.0
    return w, c, r


def test_five_and_the_areas_are_the_topics():
    assert len(INC) == 5 and set(AREAS) == set(DEFS["conversation_categories"]["politics"]["topics"])
    assert "politics" not in DEFS["conversation_categories"]["art"]["topics"]
    from systems.impressions import choices
    kids = {"id": "a", "age": 40}, {"id": "b", "age": 40}
    assert {"agree", "disagree"} <= set(choices({"definitions": DEFS}, *kids))


def test_everyone_gets_one_that_goes_with_who_they_are(two):
    w, c, r = two
    n, areas = {}, set()
    for i in range(120):
        x = {"id": f"x{i}", "age": 40, "traits": ["egalitarian", "open_minded"], "held_beliefs": []}
        n[PP.active(x, w)] = n.get(PP.active(x, w), 0) + 1
        assert len(PP.of(x, w)["areas"]) <= 2
        areas |= {len(x["politics"]["areas"])}
    assert max(n, key=n.get) == "progressive" and len(n) > 1 and areas == {0, 1, 2}
    x = {"id": "y", "age": 40, "traits": [], "held_beliefs": ["fascism"]}
    assert PP.active(x, w) == "authoritarian"
    got = [k for i in range(60) for k in PP.of({"id": f"t{i}", "age": 40, "job": {"title": "Teacher"}}, w)["areas"][:1]]
    assert got.count("education") > len(got) * .9
    kid = {"id": "k", "age": 7}
    assert PP.of(kid, w)["areas"] is None and PP.active(kid, w) and PP.prompt_line(kid, w) is None
    kid["age"] = 13
    assert isinstance(PP.of(kid, w)["areas"], list)


def test_agreeing_moves_it_and_an_area_they_follow_counts_for_more(two):
    w, c, r = two
    arg = lambda **k: dict({"by": "a", "area": "crime", "inclination": "conservative", "way": "for", "point": "more police", "taken": "agrees"}, **k)
    PP.judged(w, c, r, {"arguments": [arg(), arg(by="b", inclination="socialist", taken="disagrees")], "better": None}, "")
    assert r["politics"]["conviction"]["conservative"] == 4 and c["politics"]["conviction"]["socialist"] == 0
    r["politics"]["areas"] = ["crime"]
    PP.judged(w, c, r, {"arguments": [arg(way="against", inclination="socialist"), arg(by="b", inclination="socialist", taken=None)], "better": None}, "")
    assert r["politics"]["conviction"]["socialist"] == 14


def test_the_better_case_wins(two):
    w, c, r = two
    a, b = PP._first(c), PP._first(r)
    text = f"{a}: Taxes are too high.\n{b}: Why do you say that?\n{a}: Because small shops are closing down everywhere.\n{b}: Hm.\n{a}: Who pays then?\n{b}: No."
    assert PP.follow_ups(text, a) == (1, 1) and PP.follow_ups(text, b) == (1, 0)
    args = [{"by": s, "area": "economy", "inclination": i, "way": "for", "point": "", "taken": "disagrees"} for s, i in (("a", "conservative"), ("a", "conservative"), ("b", "socialist"))]
    assert PP.judged(w, c, r, {"arguments": args, "better": "a"}, text) == "a"
    assert c["politics"]["conviction"]["conservative"] == 23
    assert r["politics"]["conviction"]["conservative"] == 5 and r["politics"]["conviction"]["socialist"] == 15
    assert PP.judged(w, c, r, {"arguments": [], "better": "a"}, text) is None


def test_the_reader():
    d = {"a": "Ann", "b": "Bo", "text": "x", "inclinations": INC, "areas": AREAS}
    got = PR.parse("ARGUMENT: Ann | civil rights | Progressive | for | \"equal pay\" | disagrees\n- ARGUMENT: Bo | economy | socialist | against | too costly | agrees\n"
                   "ARGUMENT: Ann | x | nothing | for | y | agrees\nBETTER: Bo", d)
    assert [(x["by"], x["area"], x["inclination"], x["way"], x["taken"]) for x in got["arguments"]] == [
        ("a", "civil_rights", "progressive", "for", "disagrees"), ("b", "economy", "socialist", "against", "agrees")] and got["better"] == "b"
    assert PR.parse("NONE", d) == {"arguments": [], "better": None} and PR.parse("I can't", d) is None


def test_a_political_point_in_passing_is_taken_up(two):
    w, c, r = two
    ask = {"id": "1", "how": "conversation", "of": "talking", "what": "Ann: Hi.", "tick": w["tick"], "tags": [], "talk": {"category": "household", "topic": "economy"}, "conv": "v"}
    text = LI.prompt(IM.question(c, r, w, ask))
    assert "political point" in text and "household / economy" in text and '"political"' in text
    assert "political point" not in LI.prompt(IM.question(c, r, w, dict(ask, talk={"category": "politics", "topic": None})))
    got = LI.clean({"impressions": ["agree"], "why": "I see it that way too", "political": {"likely": 70, "area": "economy", "point": "rents"}}, IM.choices(w, c, r))
    IM.apply(c, r, w, got, ask)
    p = TL.plan(c, r, w)
    assert p["category"] == "politics" and [o["id"] for o in p["options"]] == ["economy"] and "take up the political point" in TL.prompt_line(p, "Robert", w)
    c["_take_up"] = {}
    IM.apply(c, r, w, dict(got, political={"likely": 50, "area": "economy", "point": None}), ask)
    assert not c["_take_up"]                                     # not more likely than not
    c["excluded_topics"] = {"politics": "taboo"}
    IM.apply(c, r, w, got, ask)
    assert not c["_take_up"]


def test_read_once_and_only_grown_enough(two):
    w, c, r = two
    text = "\n".join(["Ann: a", "Bo: b"] * 3)
    n = lambda: len([t for t in str(w.get("timers")).split(PP.OWNER + ":v1")]) - 1
    PP.read_later(w, "v1", c, r, text)
    once = n()
    PP.read_later(w, "v1", r, c, text)
    assert once and n() == once
    r["age"] = 9
    PP.read_later(w, "v2", c, r, text)
    assert "v2" not in w["_politics_read"]


def test_the_writer_knows_where_they_stand(two):
    w, c, r = two
    text = TS._prompt(TS.build_request(w, c, r, "call", talk={"category": "politics", "topic": "crime", "subject": None}))
    assert "is conservative, firmly" in text and "is socialist, firmly" in text


def test_the_news_counts_in_what_they_follow(two):
    w, c, _ = two
    item = {"id": "n", "headline": "Robbery", "tags": ["crime"], "sentiment": "negative"}
    PP.heard_news(c, w, item)
    assert c["politics"]["conviction"]["conservative"] == 20
    c["politics"]["areas"] = ["crime"]
    w["news"] = [item]
    NH.saw(c, w, item)
    assert c["politics"]["conviction"]["conservative"] == 21 and PP.news_on(c, w, "crime") == ["Robbery"]
