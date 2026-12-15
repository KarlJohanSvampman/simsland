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


def test_no_frequency_is_once():
    assert A.classify("clean the living room")[:2] == ("once", "once")
    assert A.classify("clean the living room every day")[:2] == ("task", "daily")
    assert A.classify("do the laundry every week")[:2] == ("task", "weekly")


def test_at_most_five_daily_least_important_dropped_and_told(monkeypatch):
    monkeypatch.setattr("systems.expectations.synthesize_expectation", lambda *a, **k: {})
    raised = []
    monkeypatch.setattr("systems.conversation_motivation.raise_intention",
                        lambda c, world, kind, target_id=None, strength=0.5, reason="", topic=None, subject=None:
                        raised.append((c["id"], kind, target_id, reason)))
    monkeypatch.setattr("brain.memory.store_memory", lambda *a, **k: None)
    m = {"id": "m", "name": "Margaret Moore", "household_id": "h",
         "relationships": {"p": {"labels": ["spouse"]}}}
    p = {"id": "p", "name": "Patrick Moore", "household_id": "h"}
    r = {"id": "r", "name": "Rachel Martinez", "household_id": "x"}
    chores = [("p", "wash the dishes"), ("p", "cook dinner"), ("p", "do the laundry"), ("p", "take out the trash"),
              ("p", "dust the shelves"), ("r", "water the plants"), ("r", "vacuum the hall")]
    ks = [{"id": f"k{i}", "created_tick": 100 + i, "parties": ["m", who], "title": "chores",
           "terms": [{"id": "t", "responsible_party": "m", "obligation": f"{ob} every day"}]} for i, (who, ob) in enumerate(chores)]
    monkeypatch.setattr(A, "_in_force", lambda world: ks)
    w = {"tick": 900000, "characters": {"m": m, "p": p, "r": r}}
    A.sync(w)
    daily = [a for a in m["agreements"] if a["mine"] and a["cadence"] == "daily"]
    assert len(daily) == 5
    gone = {a["obligation"] for a in daily} ^ {f"{ob} every day" for _, ob in chores}
    assert gone == {"water the plants every day", "vacuum the hall every day"}          # the least important
    assert all(t.get("dropped_tick") for k in ks[5:] for t in k["terms"])               # for good
    assert not any(a["contract_id"] in ("k5", "k6") for a in r.get("agreements") or [])   # off her list too
    assert any(k == "exchange_information" and t == "r" and "what comes first" in why for _, k, t, why in raised)
    A.on_speech({"character_id": "m", "target_id": "r"}, w)                            # told when they next talk
    assert any(c == "r" and k == "persuade" and t == "m" for c, k, t, _ in raised)
    assert "keeping instead" in r["cognition"]["staged_knowledge"][-1]


def test_what_the_asker_said_it_matters_counts():
    import systems.agreements as AA
    w = {"tick": 900000, "characters": {"m": {"id": "m"}, "r": {"id": "r"}}}
    base = {"activities": ["water_plants"], "with": ["r"], "_created": 0}
    low = AA.priority(w, dict(base, importance=1), "m", w["tick"])
    mid = AA.priority(w, dict(base), "m", w["tick"])
    high = AA.priority(w, dict(base, importance=5), "m", w["tick"])
    assert low < mid < high and high - low == 6
    cooking = AA.priority(w, {"activities": ["cook"], "with": ["r"], "_created": 0}, "m", w["tick"])
    assert high > cooking                                      # an essential favour beats an ordinary chore


def test_tags_carry_importance():
    from llm.conversation_tags import _importance
    assert _importance("5") == 5 and _importance(9) == 5 and _importance(0.4) == 1 and _importance("?") is None
