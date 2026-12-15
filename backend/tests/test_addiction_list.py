"""One addictions list with severity 1-3 (the user, 2026-12-15). Run: python -m pytest -q tests/test_addiction_list.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.addictions as A                              # noqa: E402

T = {"alcohol": {"threshold": 6, "cooldown_hours": 12}, "cigarettes": {"threshold": 10},
     "cannabis": {"threshold": 8}, "cocaine": {"threshold": 3}, "amphetamines": {"threshold": 3},
     "gambling": {"threshold": 6, "behavioural": True}, "porn": {"threshold": 14, "behavioural": True}}


def _w():
    return {"tick": 500, "sim_time": 1000.0, "definitions": {"addiction_templates": T, "activity_templates": {
        "hobby_poker": {"category": "gambling"}, "cook_meal": {"category": "cooking"}}}}


def test_severity_levels():
    assert [A.severity_for(n, 6) for n in (1, 3, 5, 6, 11, 12, 30)] == [0, 1, 1, 2, 2, 3, 3]


def test_usage_keeps_severity():
    w, c = _w(), {"id": "a"}
    for _ in range(6):
        A.record_usage(c, "alcohol", w)
    assert c["addictions"]["alcohol"]["severity"] == 2 and c["addictions"]["alcohol"]["first_used_tick"] == 500


def test_offgrid_events_count():
    w, c = _w(), {"id": "a"}
    got = A.note_offgrid(c, w, [{"activity": "drink_heavily"}, {"activity": "smoke"},
                                {"activity": "gamble", "lie_id": "l1"}, {"activity": "secret_meeting"}],
                         rng=random.Random(1))
    assert got == ["alcohol", "cigarettes", "gambling"]
    assert c["addictions"]["alcohol"]["usages"] == 2 and c["addictions"]["gambling"]["hidden_times"] == 1


def test_gambling_activity_counts():
    w = _w()
    c = {"id": "a"}
    w["characters"] = {"a": c}
    A.on_activity_finished({"character_id": "a", "activity_type": "hobby_poker"}, w)
    A.on_activity_finished({"character_id": "a", "activity_type": "cook_meal"}, w)
    assert list(c["addictions"]) == ["gambling"]


def test_migrate_old_stores():
    w = _w()
    c = {"id": "a", "substance_habits": {"cigarettes": {"since": 40, "asked": 90}},
         "intoxication_state": {"porn_habit": 0.3}}
    A.migrate(c, w)
    assert "substance_habits" not in c
    assert c["addictions"]["cigarettes"]["picked_up_tick"] == 40 and c["addictions"]["cigarettes"]["asked"] == 90
    assert c["addictions"]["porn"]["usages"] == 20 and c["addictions"]["porn"]["severity"] == 2
