"""After a conversation the pair rests: the rest of what they wanted with each other eases and isn't renewed for a while,
loneliness doesn't send them straight back to the same person, and failed plans aren't 'good news'."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import conversation_motivation as M


def _w(tick=100000):
    return {"tick": tick, "characters": {}}


def test_rest_with_eases_and_blocks_renewal():
    w = _w(); c = {"id": "p", "social_intentions": []}
    M.raise_intention(c, w, "seek_reassurance", "r", 0.45, "you need to vent")
    M.raise_intention(c, w, "catch_up", "r", 0.3, "first time today")
    M.raise_intention(c, w, "catch_up", "d", 0.3, "first time today")
    M.rest_with(c, w, "r")
    s = {(i["intention"], i["target_id"]): i["strength"] for i in c["social_intentions"]}
    assert s[("seek_reassurance", "r")] == round(0.45 * M.REST_FACTOR, 4) and s[("catch_up", "d")] == 0.3
    M.rest_with(c, w, "r")                                # archived twice: eased once
    assert [i for i in c["social_intentions"] if i["intention"] == "seek_reassurance"][0]["strength"] == \
        round(0.45 * M.REST_FACTOR, 4)
    w["tick"] += 600
    M.raise_intention(c, w, "seek_reassurance", "r", 0.45, "you need to vent")
    i = [x for x in c["social_intentions"] if x["intention"] == "seek_reassurance"][0]
    assert i["strength"] < 0.45                           # not renewed while resting
    w["tick"] += M.PAIR_REST_S
    M.raise_intention(c, w, "seek_reassurance", "r", 0.45, "you need to vent")
    assert i["strength"] == 0.45


def test_loneliness_skips_who_they_just_talked_with(monkeypatch):
    import systems.social as S
    import core.clock as CL
    monkeypatch.setattr(S, "social_need_score", lambda c: 0.9)
    monkeypatch.setattr(S, "ensure_social_state", lambda c: None)
    monkeypatch.setattr(CL, "now_ts", lambda w: 50000)
    w = {"tick": 1, "characters": {"r": {"id": "r", "name": "Rachel"}, "d": {"id": "d", "name": "Daniel"}}}
    c = {"id": "p", "active_intentions": [], "_talked": {"r": 49000},
         "relationships": {"r": {"friendship": 80, "familiarity": 90}, "d": {"friendship": 20, "familiarity": 50}}}
    S.generate_social_intentions(c, w)
    soc = [i for i in c["active_intentions"] if i["type"] == "socialize"]
    assert soc and soc[0]["target_id"] == "d", soc


def test_failed_plan_is_not_good_news(monkeypatch):
    w = _w()
    c = {"id": "p", "social_intentions": [{"intention": "share_excitement", "target_id": "r", "strength": 0.5,
                                           "subject": "I couldn't manage it (couldn't catch up)", "renewed_tick": w["tick"]}],
         "memories": [{"tick": w["tick"] - 10, "importance": 0.5, "tags": ["plan", "blocked", "leisure"],
                       "text": "I couldn't manage it (drink_water was interrupted)."}],
         "_motivation_seen_tick": w["tick"] - 100}
    monkeypatch.setattr(M, "_confidant", lambda *a, **k: "r")
    M.refresh(c, w)
    assert not [i for i in c["social_intentions"] if i["intention"] == "share_excitement"], c["social_intentions"]
