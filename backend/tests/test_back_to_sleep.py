"""Woken in the night: back to bed, not "the sleep failed" (live, 2026-12-15). Run: python -m pytest -q tests/test_back_to_sleep.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brain.actionplans import runner as R                     # noqa: E402

W = {"tick": 5}


def test_woken_goes_back_to_sleep():
    att = {"activity_type": "sleep"}
    assert R._back_to_sleep(att, {"reason": "Christopher Carter woke them up"}, "failed", W)
    assert R._back_to_sleep(att, {"reason": "they needed the toilet urgently"}, "failed", W)
    assert att["vars"]["back_to_sleep"] == 2 and att["trace"][-1]["what"] == "woken"


def test_not_for_other_reasons_or_other_steps():
    assert not R._back_to_sleep({"activity_type": "sleep"}, {"reason": "the school bell: time to go"}, "failed", W)
    assert not R._back_to_sleep({"activity_type": "sleep"}, {"reason": "they woke up starving"}, "failed", W)
    assert not R._back_to_sleep({"activity_type": "eat_meal"}, {"reason": "X woke them up"}, "failed", W)
    assert not R._back_to_sleep({"activity_type": "sleep"}, {"reason": "X woke them up"}, "done", W)


def test_gives_up_after_a_few():
    att = {"activity_type": "sleep"}
    for _ in range(R.BACK_TO_SLEEP_MAX):
        assert R._back_to_sleep(att, {"reason": "X woke them up"}, "failed", W)
    assert not R._back_to_sleep(att, {"reason": "X woke them up"}, "failed", W)


# ── woken with a request: do it first (or say why not), then back to bed ──
import systems.woken as WK                                    # noqa: E402


def _pair():
    kid = {"id": "c9", "name": "Christopher Carter", "first_name": "Christopher", "building_id": "h3"}
    bro = {"id": "a6", "name": "Alexander Carter", "first_name": "Alexander", "building_id": "h3", "active_intentions": []}
    return {"tick": 100, "characters": {"c9": kid, "a6": bro}}, kid, bro


def test_only_talk_then_bed():
    w, kid, bro = _pair()
    WK.note(bro, w, "c9", "Hey Alexander, wake up")
    assert not WK.pending(bro, w) and "_woken" not in bro


def test_took_something_on_comes_first():
    w, kid, bro = _pair()
    WK.note(bro, w, "c9", "wake up, I'm hungry")
    bro["active_intentions"].append({"type": "feed_child_c9", "priority": 50, "created_at": 120})
    bro["active_intentions"].append({"type": "brush_teeth", "priority": 30, "created_at": 120})
    assert WK.pending(bro, w)
    assert bro["active_intentions"][0]["priority"] == WK.COMMIT_PRIORITY      # above a night's sleep
    bro["agreements"] = [{"mine": True, "kind": "once", "with": ["c9"], "since_tick": 130, "status": "pending"}]
    assert len(WK.commitments(bro, w)) == 2


def test_cant_do_it_says_why(monkeypatch):
    w, kid, bro = _pair()
    WK.note(bro, w, "c9", "wake up, I'm hungry")
    i = {"type": "feed_child_c9", "priority": 50, "created_at": 120}
    bro["active_intentions"].append(i)
    said = []
    monkeypatch.setattr("systems.incidental_speech.fire_incidental",
                        lambda c, kind, text, world, target_id=None: said.append((text, target_id)))
    monkeypatch.setattr("brain.memory.store_memory", lambda *a, **k: None)
    WK.tell_cant(bro, w, i, "there's nothing in the fridge")
    assert said and "can't -- there's nothing in the fridge" in said[0][0] and said[0][1] == "c9"
    assert i not in bro["active_intentions"] and not WK.pending(bro, w)
