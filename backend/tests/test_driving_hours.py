"""Driving lessons and tests are in the daytime (systems/driver_license.py). Run: python -m pytest -q tests/test_driving_hours.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import driver_license as DL, offgrid              # noqa: E402


def test_no_lesson_at_night(monkeypatch):
    sent = []
    monkeypatch.setattr(offgrid, "send_offgrid", lambda c, w, reason, m: sent.append(reason) or True)
    w, st = {"tick": 100, "calendar": {"hour": 4}}, {"next_action_tick": 100}
    DL._dispatch_lesson({}, w, st)
    DL._dispatch_test({}, w, st)
    assert not sent and st["next_action_tick"] == 3700
    w["calendar"]["hour"] = 10
    DL._dispatch_lesson({}, w, st)
    DL._dispatch_test({}, w, st)
    assert sent == ["driving_lesson", "driving_test"]
