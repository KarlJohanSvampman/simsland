"""A sixteen-year-old answers for more than a ten-year-old (the user, 2026-12-30). Run: python -m pytest -q tests/test_fair_to_expect.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems.age_rules import OLDER_MORE, expectations_at_home, expectations_between, fair_to_expect   # noqa: E402

DAD = {"id": "d", "name": "Marcus Bennett", "age": 41, "age_group": "adult", "household_id": "h", "relationships": {"t": {"kinship": "parent"}}}
THEO = {"id": "t", "name": "Theo Bennett", "age": 10, "age_group": "child", "household_id": "h", "relationships": {"d": {"kinship": "child"}}}
LEO = {"id": "l", "name": "Leo Novak", "age": 16, "age_group": "teen"}
W = {"tick": 5, "characters": {c["id"]: c for c in (DAD, THEO, LEO)}, "households": {"h": {"members": ["d", "t"]}}, "definitions": {}}


def test_by_age():
    assert len({fair_to_expect(a) for a in (3, 6, 10, 12, 14, 16)}) == 6 and fair_to_expect(18) is None and fair_to_expect(None) is None
    assert "small jobs when reminded" in fair_to_expect(10) and "real share of the chores" in fair_to_expect(16)


def test_in_a_conversation():
    assert expectations_between(DAD, {"age": 38}) == []
    lines = expectations_between(DAD, THEO)
    assert lines[0].startswith("At 10, what can be asked of Theo") and lines[-1] == OLDER_MORE


def test_the_writer_is_told():
    from llm.talk_script import _ages
    lines = _ages(DAD, THEO, W)
    assert any("Marcus is Theo's parent" in x for x in lines) and OLDER_MORE in lines
    assert not any("parent, and speaks" in x for x in _ages(DAD, LEO, W))


def test_at_home():
    assert expectations_at_home(THEO, W).startswith("What can be asked of you at your age")
    assert "Theo" in expectations_at_home(DAD, W) and expectations_at_home({"age": 30, "household_id": "x"}, W) is None


def test_log_notes_are_not_memories():
    from systems.conversation_associations import _NOTE
    assert _NOTE.search("Use seat (chair modern a): timed out after <1 min of ? planned -- stuck in the walking phase")
    assert not _NOTE.search("Went to the park with Rachel; we planned the trip in a few minutes.")
