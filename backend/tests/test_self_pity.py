"""Self-pity (systems/self_pity.py) and what a mood looks like to others (systems/demeanour.py).
Run: python -m pytest -q tests/test_self_pity.py"""
import json
import os
import random
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

from house_world import make_world                             # noqa: E402
from systems.schema_defaults import ensure_world_defaults      # noqa: E402
from systems import conversation_acts as CA, conversation_motivation as CM, coping, mind_review as MR, offgrid, self_pity as SP   # noqa: E402
from systems.demeanour import looks                            # noqa: E402
from brain import emotion as EM, intentions as BI              # noqa: E402
from brain.memory import store_memory                          # noqa: E402

DEFS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../simulations/default/definitions.json")))
T = 5_000_000


class Always(random.Random):
    def random(self):
        return 0.0


@pytest.fixture
def wc():
    w = make_world()
    w["tick"] = T
    ensure_world_defaults(w)
    w["definitions"] = dict(w.get("definitions") or {}, mood_templates=DEFS["mood_templates"], company_templates=DEFS["company_templates"],
                            trait_templates=DEFS["trait_templates"])
    w["calendar"] = {"hour": 14, "minute": 0, "weekday": "Tuesday"}
    BI.set_current_tick(T)
    MR.use_world(w)
    for c in w["characters"].values():
        c.update(age=40, age_group="adult", active_intentions=[], social_intentions=[], memories=[], traits=[], personality_traits=[],
                 activity=None, stress=0, mood=None, emotion="calm", grievances=[], mental_health=[], appointments=[], lt_needs={},
                 employed=False, relationships={}, schedule={"week": {}})
        for k in ("off_grid", "travel_state", "conversation", "self_pity"):
            c.pop(k, None)
    return w, w["characters"]["joseph"], w["characters"]["robert"]


def _bad(c, w, text="I was turned down again", tag="rejected"):
    store_memory(c, text, importance=0.7, tags=[tag], tick=w["tick"])


def _step(w, c, s=600):
    w["tick"] += s
    BI.set_current_tick(w["tick"])
    SP.live(c, w)


def test_traits_decide_how_much_a_bad_day_adds(wc):
    w, c, _ = wc
    got = {}
    for name, traits in {"gloomy": ["pessimistic", "cynical", "dramatic"], "average": [], "sunny": ["optimistic", "naive", "self_ironic"]}.items():
        c.update(traits=traits, memories=[])
        c.pop("self_pity", None)
        SP.live(c, w)
        w["tick"] += 1
        _bad(c, w)
        _step(w, c)
        got[name] = SP.level(c)
    assert got["gloomy"] > 1.7 * got["average"] and got["average"] > 1.7 * got["sunny"] > 0, got
    assert "dramatic" in DEFS["trait_templates"] and "self_ironic" in DEFS["trait_templates"]


def test_time_and_good_things_take_it_away_and_repeats_count_less(wc):
    w, c, r = wc
    SP.live(c, w)
    steps = []
    for _ in range(3):
        before = SP.level(c)
        w["tick"] += 1
        _bad(c, w)
        _step(w, c)
        steps.append(SP.level(c) - before)
    assert steps[0] > steps[1] > steps[2]
    SP.of(c)["level"] = 60
    for _ in range(30):
        _step(w, c, 3600)
    assert 25 < SP.level(c) < 35
    before = SP.level(c)
    store_memory(c, "I got the promotion", importance=0.8, tags=["promotion"], tick=w["tick"] + 1)
    _step(w, c)
    assert SP.level(c) < before - 5
    SP.of(c)["level"] = 40
    SP.on_speech({"character_id": "robert", "target_id": "joseph", "utterance": "I'm here for you"}, w)
    assert SP.level(c) == 38.5
    SP.on_speech({"character_id": "robert", "target_id": "joseph", "utterance": "you're pathetic"}, w)
    assert SP.level(c) > 40


def test_old_memories_are_not_news(wc):
    w, c, _ = wc
    _bad(c, w)
    SP.live(c, w)
    _step(w, c)
    assert SP.level(c) == 0


def test_low_enough_drink_and_drugs_tempt_adults_only(wc):
    w, c, _ = wc
    calm = coping.distress(c, w), coping.susceptibility(c, w)
    SP.of(c)["level"] = 80
    assert coping.distress(c, w) >= 0.8 and coping.susceptibility(c, w) > calm[1]
    SP.of(c)["level"] = 30
    assert (coping.distress(c, w), coping.susceptibility(c, w)) == calm
    SP.of(c)["level"] = 100
    c["age"] = 16
    assert coping.maybe_start(c, w, Always()) is None


def test_chores_slip_but_never_the_children(wc):
    w, c, _ = wc

    def prio(t, cat, **k):
        c["active_intentions"] = []
        BI.add_intention(c, {"type": t, "category": cat, "priority": 50, "reason": "x", **k})
        return c["active_intentions"][0]["priority"]
    assert prio("clean_zone", "chores") == 50
    SP.of(c)["level"] = 80
    assert prio("clean_zone", "chores") == 30
    assert prio("feed_child", "chores") == 50 and prio("tidy", "chores", child_id="x") == 50 and prio("make_dinner", "food") == 50


def test_blames_sooner_and_defends(wc):
    w, c, r = wc
    c["grievances"] = [{"caused_by": "robert", "weight": 3.0, "event_type": "ignored", "tick": T}]
    before = CA.score(c, r, w, "request")
    CM.refresh(c, w)
    assert not any(i["intention"] == "resolve_tension" for i in c["social_intentions"])
    SP.of(c)["level"] = 80
    after = CA.score(c, r, w, "request")
    assert after["debate"][0] > before.get("debate", (0,))[0] + 1.5 and after["compromise"][0] < before["compromise"][0]
    assert after["criticism"][0] > before["criticism"][0]
    CM.refresh(c, w)
    assert {"resolve_tension", "get_attention"} <= {i["intention"] for i in c["social_intentions"]}


def test_it_shows_to_others_and_to_themselves(wc):
    from brain.context_builder import build_scene_description
    from llm import talk_script
    w, c, r = wc
    assert looks(c) == ""
    SP.add(c, w, 50, "lost the job", "fired")
    SP.of(c)["level"] = 80
    r["perception"] = {"visible_people": [{"id": "joseph", "name": "Joseph", "appears": "calm"}]}
    assert "shoulders slumped" in build_scene_description(r, w)
    lines = "\n".join(talk_script.person(c, w, r))
    assert "shoulders slumped" in lines and "defensive" in lines and "lost the job" in lines
    assert "lost the job" in SP.say(c)
    c["traits"] = ["secretive"]
    assert "slumped shoulders" in looks(c) and "worn down" not in looks(c)          # hides some of it
    c["activity"] = {"type": "sleep"}
    assert looks(c) == ""


def test_the_sad_mood_can_happen_and_lifts(wc):
    w, c, _ = wc
    SP.live(c, w)
    EM.update_emotion(c, w)
    assert not c.get("mood") or c["mood"]["id"] != "sad"
    c["mood"], c["_mood_cooldown_until_ts"] = None, 0
    SP.of(c)["level"] = 70
    _step(w, c)
    EM.update_emotion(c, w)
    EM.update_emotion(c, w)
    assert c["mood"]["id"] == "sad" and c["emotion"] == "sad"


def test_wanting_help_goes_to_a_therapist_or_to_someone(wc):
    w, c, r = wc
    c["relationships"] = {"robert": {"friendship": 70, "trust": 70, "respect": 60}}
    r["household_id"] = c["household_id"]
    SP.of(c)["level"] = 80
    got = set()
    for i in range(30):
        c["appointments"], c["social_intentions"] = [], []
        got.add("therapist" if SP.seek(c, w, random.Random(i)) == "therapist" else "someone")
        assert c["appointments"] or any(x["intention"] == "seek_counsel" for x in c["social_intentions"])
    assert got == {"therapist", "someone"}
    c["age"] = 9
    c["appointments"] = []
    assert SP.book_therapist(c, w) is None


def test_the_appointment_fits_round_work_and_helps(wc, monkeypatch):
    w, c, _ = wc
    c["mental_health"] = ["depression"]
    c["schedule"] = {"week": {d: [{"start": "08:00", "end": "15:00", "activity": "work"}] for d in SP.DAYS}}
    for i in range(40):
        c["appointments"] = []
        a = SP.book_therapist(c, w, rng=random.Random(i))
        into = a["tick"] - (T - 14 * 3600)
        assert into % 86400 // 3600 in (16, 17) and (1 + into // 86400) % 7 < 5
    went = {}
    monkeypatch.setattr(offgrid, "send_offgrid", lambda c_, w_, reason, mins: went.update(reason=reason, mins=mins) or True)
    w["tick"] = a["tick"]
    offgrid.resolve_due_appointments(c, w)
    assert went == {"reason": "individual_therapy", "mins": 50} and a["fulfilled"]
    from systems import offgrid_roster
    assert offgrid_roster.kind_of("individual_therapy") == "appointment"
    SP.of(c)["level"] = 80
    SP.on_returned({"character_id": "joseph", "reason": "individual_therapy"}, w)
    assert SP.level(c) == 55 and c["mental_health_treatment"]["depression"]["in_therapy"]
    assert sum(not x["fulfilled"] for x in c["appointments"]) == 1                   # and again next week


def test_someone_in_the_room_notices_and_offers(wc):
    w, c, r = wc
    r["household_id"], r["room_id"], c["room_id"] = c["household_id"], "kitchen", "kitchen"
    w["characters"]["kathleen"]["room_id"] = "bedroom"
    SP._seen_by(c, w, Always())
    assert not r["social_intentions"]
    SP.of(c)["level"] = 70
    SP._seen_by(c, w, Always())
    offer = next(i for i in r["social_intentions"] if i["intention"] == "offer_counsel")
    assert offer["target_id"] == "joseph" and "sighing" in offer["reason"]
    assert not any(i["intention"] == "offer_counsel" for i in w["characters"]["kathleen"]["social_intentions"])
    rng, n = random.Random(1), {}
    for lv in (40, 90):
        SP.of(c)["level"], n[lv] = lv, 0
        for _ in range(3000):
            r.update(_noticed_low={}, social_intentions=[])
            SP._seen_by(c, w, rng)
            n[lv] += bool(r["social_intentions"])
    assert n[90] > 1.6 * n[40] > 0, n


def _conv(c, r, want, lines, theirs=None):
    conv = {"id": "x", "plan": {"speaker": {"id": c["id"], "intention": want}, "listener": {"intention": theirs or "catch_up"}}}
    return conv, [{"speaker": (c, r)[i % 2]["id"], "utterance": t} for i, t in enumerate(lines)]


def test_being_heard_helps_small_talk_does_not(wc):
    w, c, r = wc
    ls = ["It's been a rotten week.", "What happened?", "They let me go.", "That's awful. I'm glad you told me."]
    for want, theirs, n, helps in (("seek_counsel", None, 4, True), ("catch_up", "offer_counsel", 4, True), ("catch_up", None, 4, False), ("seek_counsel", None, 2, False)):
        c["self_pity"] = {"level": 60.0, "log": []}
        conv, lines = _conv(c, r, want, ls[:n], theirs)
        SP.talked(w, conv, lines, ["joseph", "robert"])
        assert (SP.level(c) < 55) == helps, (want, theirs, n)
    c["self_pity"] = {"level": 60.0, "log": []}
    conv, lines = _conv(c, r, "seek_counsel", ls[:3] + ["You're pathetic."])
    SP.talked(w, conv, lines, ["joseph", "robert"])
    assert SP.level(c) == 60


def test_days_of_it_can_end_in_depression_not_a_bad_evening(wc):
    w, c, _ = wc
    SP.live(c, w)
    SP.of(c)["level"] = 90
    _step(w, c)
    SP._maybe_depression(c, w, Always())
    assert c["mental_health"] == []
    w["tick"] += 3 * 86400
    SP._maybe_depression(c, w, Always())
    assert c["mental_health"] == ["depression"]


def test_a_sweep_and_the_persona_view(wc):
    from systems.personality_profile import read as view
    w, c, r = wc
    c["traits"] = ["pessimistic"]
    SP.sweep(w)
    w["tick"] += 1
    _bad(c, w)
    w["tick"] += 600
    SP.sweep(w)
    v = view(c, w)["self_pity"]
    assert v["level"] > 0 and v["more"] == ["pessimistic"] and v["log"][0]["by"] > 0 and v["therapist"] is None
