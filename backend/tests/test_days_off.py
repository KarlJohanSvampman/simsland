"""Days off come from the calendar and from being worn out, not dice (the user, 2026-12-29). Run: python -m pytest -q tests/test_days_off.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems.scheduling import _days_off, generate_week_schedule   # noqa: E402

WORK = {"monday", "tuesday", "wednesday", "thursday", "friday"}


def test_days_off():
    c = {"id": "a", "stress": 20}
    christmas = {"calendar": {"year": 2026, "month": 12, "day": 21}}                 # a Monday; the 25th is a Friday
    usual = {"calendar": {"year": 2026, "month": 3, "day": 2}}
    assert _days_off(c, christmas, WORK, False) == {"friday"} and _days_off(c, christmas, WORK, True) == set()
    assert all(_days_off(c, usual, WORK, False) == set() for _ in range(50))
    c["stress"] = 90
    assert [_days_off(c, usual, WORK, False) for _ in range(3)] == [set(), set(), {"friday"}]


def test_the_week():
    c = {"id": "a", "stress": 10, "employment_contract": {"work_hours": [9, 17], "work_days": [1, 2, 3, 4, 5]}}
    w = {"calendar": {"year": 2026, "month": 12, "day": 21}, "characters": {"a": c}, "definitions": {}, "households": {}}
    week = generate_week_schedule(c, w)["week"]
    does = lambda d: {b["activity"] for b in week[d]}                                # noqa: E731
    assert "work" in does("monday") and "work" not in does("friday") and "holiday" in does("friday")
    assert week == generate_week_schedule(c, w)["week"]
