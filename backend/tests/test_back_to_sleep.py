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
