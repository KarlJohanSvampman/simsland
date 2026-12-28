"""Voice profile (vocabulary, talkativeness, profanity, catchphrases, intelligibility, authority), the authority line,
and mishearing / misunderstanding planned into a written conversation and recorded when not cleared up."""
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import voice as V
from systems import misunderstanding as M

DEFS = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "simulations", "default", "definitions.json")))
W = {"definitions": {"speech_style_registry": DEFS["speech_style_registry"]}, "characters": {}, "tick": 100}


def _c(cid, **kw):
    c = {"id": cid, "name": cid.title() + " Smith", "first_name": cid.title(), "age": 40, "traits": []}
    c.update(kw)
    return c


def test_vocabulary_by_age_and_education():
    rng = random.Random(1)
    assert V.roll_vocabulary(_c("k", age=7), rng) == "Basic Child"
    assert V.roll_vocabulary(_c("t", age=15), rng) in ("Basic Adolescent", "Articulate Adolescent")
    assert V.roll_vocabulary(_c("d", education="doctorate"), rng) == "Academic Level"
    assert V.roll_vocabulary(_c("e", age=72, education="none"), rng) in ("Basic Elder", "Moderate Elder")


def test_profile_filled_in_without_rerolling():
    c = _c("pat", traits=["confident", "aggressive"])
    old = V.ensure(c)
    axes = {a: old[a] for a in V.AXES}
    for k in ("vocabulary", "talkativeness", "profanity", "catchphrases", "authority", "intelligibility"):
        old.pop(k, None)
    v = V.ensure(c, W)
    assert {a: v[a] for a in V.AXES} == axes
    assert v["vocabulary"] in V.VOCABULARY and 0 <= v["talkativeness"] <= 4 and v["profanity"] in V.PROFANITY
    assert v["authority"] > 0.5 and 0.2 <= v["intelligibility"] <= 0.98 and c["speech_style"]
    d = V.describe(c, W)
    assert "Vocabulary (" in d and "Talkativeness:" in d and "Swearing:" in d
    c["voice"]["catchphrases"] = ["at the end of the day"]
    assert '"at the end of the day"' in V.describe(c, W)


def test_new_styles_exist_and_kids_skip_adult_ones():
    for s in ("streetslang", "formal", "immigrant", "countryside", "robotic", "childlike_adult", "intimidating",
              "pragmatic_instructive", "disorganized", "plain_spoken"):
        assert s in DEFS["speech_style_registry"]
    for i in range(40):
        k = _c(f"kid{i}", age=6)
        assert V.ensure_style(k, W) not in ("childlike_adult", "intimidating", "immigrant", "formal")


def test_authority_settles_or_sparks():
    boss = _c("b", traits=["confident", "stern"], mood={"id": "neutral"})
    angry = _c("a", mood={"id": "irritable"})
    V.ensure(boss, W)
    boss["voice"]["authority"] = 0.8
    assert "calms down" in V.authority_effect(boss, angry, W)
    meek = _c("m")
    V.ensure(meek, W)
    meek["voice"]["authority"] = 0.2
    hot = _c("h", mood={"id": "furious"}, traits=["stubborn", "hot_tempered"])
    assert "argument" in V.authority_effect(meek, hot, W)
    assert V.authority_effect(meek, _c("calm", mood={"id": "neutral"}), W) is None


def test_chance_drops_with_familiarity_and_rises_with_unclear_speech():
    s, l = _c("s"), _c("l")
    V.ensure(s, W); V.ensure(l, W)
    s["voice"]["intelligibility"] = 0.4
    p0 = M.chance(s, l, W)
    l["conversation_log"] = [{"participants": ["l", "s"]}] * 12
    assert M.chance(s, l, W) < p0 / 2
    s["voice"]["intelligibility"] = 0.95
    l["conversation_log"] = []
    assert M.chance(s, l, W) < p0


def test_style_from_traits():
    s = _c("s")
    assert M.style(_c("l", traits=["impatient"]), s, W)[0] == "frustrated"
    assert M.style(_c("l", traits=["patient"]), s, W)[0] == "patient"
    assert M.style(_c("l"), s, W)[0] == "asks_again"
    assert M.style(dict(_c("l", traits=["judgmental"]), _building={"prejudice": 0.5}), s, W)[0] == "prejudice"


def test_plan_parse_and_record(monkeypatch):
    a, b = _c("pat"), _c("meg", traits=["insecure"])
    V.ensure(a, W); V.ensure(b, W)
    a["voice"]["intelligibility"] = 0.2
    w = dict(W, characters={"pat": a, "meg": b})
    p = None
    for i in range(50):
        p = M.plan(w, a, b, rng=random.Random(i))
        if p and p["listener"] == "meg":
            break
    assert p and "MISCONCEPTION:" in p["brief"]
    from llm import talk_script as T
    req = {"a_name": "Pat Smith", "b_name": "Meg Smith", "misunderstanding": p}
    lines = T.parse(req, "Pat [smalltalk]: Nice hat.\nMeg [question]: My what?\nPat [answer]: Your hat!\n"
                         "MISCONCEPTION: Meg thinks Pat called her fat.")
    assert len(lines) == 3 and lines[-1]["misconception"] == "Meg thinks Pat called her fat."
    import systems.grievances as G
    monkeypatch.setattr(G, "add_grievance", lambda *a, **k: None)
    e = M.record(w, p, lines[-1]["misconception"])
    assert e and b["misconceptions"][-1]["about"] == "pat"
    assert M.record(w, p, "none") is None
