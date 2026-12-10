"""A watched TV reads out one of the 10 latest news items it hasn't said among its last 10, at most every 5 min."""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import tv_news as TV


def _world(n_news=14):
    tv = {"id": "tv1", "template": "television"}
    c = {"id": "a", "activity": {"type": "watch_tv", "phase": "using", "target_id": "tv1"}}
    news = [{"id": f"n{i}", "headline": f"Headline {i}", "summary": f"Story {i} in full.", "tick": i, "source": "m1"}
            for i in range(n_news)]
    return {"tick": 10000, "props": [tv], "characters": {"a": c}, "news": news,
            "media": [{"id": "m1", "name": "Channel 5"}]}, tv, c


def test_speaks_latest_without_repeats(monkeypatch):
    monkeypatch.setattr(TV, "_dirty", lambda w, tv: None)
    w, tv, c = _world()
    said = []
    rng = random.Random(3)
    for k in range(40):
        w["tick"] += TV.MIN_GAP_S
        TV.sweep(w, rng=rng)
        if tv.get("current_speech") and tv["current_speech"]["news_id"] not in said[-1:]:
            said.append(tv["current_speech"]["news_id"])
        tv["current_speech"] = None
    latest = {f"n{i}" for i in range(4, 14)}
    assert said and set(said) <= latest                                  # only ever the 10 latest
    assert len(said[:10]) == len(set(said[:10]))                         # no repeats within 10
    assert any(s.startswith("On the TV: Channel 5: Headline") for s in c["cognition"]["staged_knowledge"])


def test_gap_and_no_viewers(monkeypatch):
    monkeypatch.setattr(TV, "_dirty", lambda w, tv: None)
    w, tv, c = _world()
    monkeypatch.setattr(TV, "CHANCE", 1.0)
    TV.sweep(w)
    first = tv["current_speech"]["news_id"]
    w["tick"] += 60
    tv["current_speech"] = None
    TV.sweep(w)
    assert tv.get("current_speech") is None                              # not within 5 minutes
    c["activity"] = None
    w["tick"] += TV.MIN_GAP_S
    TV.sweep(w)
    assert tv.get("current_speech") is None and first                    # nobody watching: silent


def test_bubble_expires(monkeypatch):
    monkeypatch.setattr(TV, "_dirty", lambda w, tv: None)
    monkeypatch.setattr(TV, "CHANCE", 1.0)
    w, tv, c = _world()
    TV.sweep(w)
    assert tv["current_speech"]
    w["tick"] += TV.SHOW_S
    TV.expire(w)
    assert tv["current_speech"] is None and not w["_tv_speaking"]


def test_nothing_new_says_nothing(monkeypatch):
    monkeypatch.setattr(TV, "_dirty", lambda w, tv: None)
    monkeypatch.setattr(TV, "CHANCE", 1.0)
    w, tv, c = _world(n_news=3)
    tv["_tv_said"] = ["n0", "n1", "n2"]
    TV.sweep(w)
    assert tv.get("current_speech") is None
