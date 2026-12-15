"""A rule is one rule: binding both of them, or agreed again in other words (live 2026-12-15, Margaret).
Run: python -m pytest -q tests/test_agreement_rules_once.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.agreements as A                               # noqa: E402


def test_same_rule():
    assert A.same_rule("knock or call before entering", "knock or call before entering each other's homes")
    assert A.same_rule("Knock before entering!", "knock before entering")
    assert not A.same_rule("knock or call before entering", "no shouting in the house")


def test_one_entry_per_rule(monkeypatch):
    monkeypatch.setattr("systems.expectations.synthesize_expectation", lambda *a, **k: {})
    m, r = {"id": "m", "name": "Margaret Moore"}, {"id": "r", "name": "Rachel Martinez"}
    old = {"id": "k_old", "created_tick": 100, "parties": ["m", "r"], "title": "Respecting each other's boundaries",
           "terms": [{"id": "t1", "responsible_party": "r", "obligation": "knock or call before entering each other's homes"}]}
    new = {"id": "k_new", "created_tick": 200, "parties": ["m", "r"], "title": "Respecting each other's boundaries",
           "terms": [{"id": "t1", "responsible_party": "r", "obligation": "knock or call before entering"},
                     {"id": "t2", "responsible_party": "m", "obligation": "knock or call before entering"}]}
    w = {"tick": 300, "characters": {"m": m, "r": r}}
    monkeypatch.setattr(A, "_in_force", lambda world: [old, new])
    A.sync(w)
    rules = [a for a in m["agreements"] if a["kind"] == "rule"]
    assert len(rules) == 1 and rules[0]["contract_id"] == "k_new" and rules[0]["mutual"]
    assert any("both of you" in line for line in A.prompt_lines(m, w))
