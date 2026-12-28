"""The news once a day, as an activity (systems/news_habit.py). Run: python -m pytest -q tests/test_news_habit.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

import sim_loop                                                # noqa: E402,F401
from test_self_pity import DEFS, wc                            # noqa: E402,F401
from systems import action_router as AR, hobby_time, news_habit as NH, occupancy, topic_lists as TL  # noqa: E402


@pytest.fixture
def n(wc, monkeypatch):
    w, c, r = wc
    w["definitions"].update({k: DEFS[k] for k in ("conversation_categories", "conversation_rules")})
    w["news"] = [{"id": f"n{i}", "headline": f"Story {i}", "tags": [], "tick": i} for i in range(6)]
    c.update(topic_lists={}, excluded_topics={})
    for k in ("_news_seen", "_news_fresh", "_news_day", "_to_resume"):
        c.pop(k, None)
    monkeypatch.setattr(hobby_time, "_free", lambda c_, w_: not (c_.get("activity") or {}).get("type"))
    monkeypatch.setattr(AR, "_require_phone", lambda *a: True)
    monkeypatch.setattr(occupancy, "interrupt_activity", lambda c_, w_, **k: c_.update(activity=None))
    monkeypatch.setattr(AR, "_co_present_characters", lambda *a: [])
    return w, c, r


def test_read_once_a_day_and_known_from_then_on(n):
    w, c, _ = n
    assert NH.seen(c, w) == [] == NH.new_to_them(c, w)
    NH.day(c, w)
    assert c["activity"]["type"] == "browse_news" and len(NH.seen(c, w)) == 1
    assert len(NH.new_to_them(c, w)) == 1 and NH.new_to_them(c, w) == []
    c["activity"] = None
    NH.day(c, w)
    assert c["activity"] is None
    from systems.topic_facts import FACTS
    assert FACTS["news"](c, {"id": "z"}, w) == [NH.seen(c, w)[0]["headline"]]


def test_it_waits_for_what_matters_and_the_rest_gives_way(n):
    w, c, _ = n
    c["activity"] = {"type": "sleep"}
    NH.day(c, w)
    assert c["activity"] == {"type": "sleep"} and "_news_day" not in c
    c["activity"] = {"type": "read_book", "phase": "using", "phase_started_tick": w["tick"], "duration": 3000}
    NH.day(c, w)
    assert c["activity"]["type"] == "browse_news" and c["_to_resume"]["type"] == "read_book"


def test_it_puts_the_news_on_top_or_it_doesnt(n):
    w, c, r = n
    TL.of(c, r, w)
    get = lambda: [x["id"] for x in c["topic_lists"][r["id"]]["topics"]]
    c["topic_lists"][r["id"]]["topics"] = [TL._new(i, 0) for i in ("art", "plans", "media")]
    dice = lambda v: type("R", (), {"random": lambda s: v})()
    done = {"character_id": c["id"], "activity_type": "browse_news"}
    NH.finished(done, w, dice(.9))
    assert get() == ["art", "plans", "media"]
    NH.finished(done, w, dice(0))
    assert get() == ["art", "plans", "media"]                    # once a day
    c.pop("_news_thrown")
    NH.finished(done, w, dice(0))
    TL.hour(c, w)
    assert get() == ["media", "art", "plans"]


def test_nobody_worries_about_news_they_havent_seen(n):
    from systems import worry_cases as WC
    w, c, _ = n
    w["news"] = [{"id": "x", "headline": "Crime wave in town", "summary": "", "tags": ["crime"], "sentiment": "negative", "tick": w["tick"]}]
    c["worry_cases"], c["focus_state"] = {}, {}
    assert "area:crime" not in WC.poll_worries(c, w)["started"]
    NH.saw(c, w, w["news"][0])
    assert any(x.startswith("area:") for x in WC.poll_worries(c, w)["started"])
