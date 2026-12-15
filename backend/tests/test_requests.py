"""Asked to do something: comply, refuse, excuse, or say yes and not mean it -- stated (the user, 2026-12-15).
Run: python -m pytest -q tests/test_requests.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.requests as Q                                  # noqa: E402


def _w(traits=()):
    pam = {"id": "p", "name": "Pamela Martinez", "first_name": "Pamela", "relationships": {}}
    dan = {"id": "d", "name": "Daniel Martinez", "first_name": "Daniel", "traits": list(traits), "relationships": {"p": {"respect": 50}}}
    return {"tick": 1000, "characters": {"p": pam, "d": dan}, "social_contracts": {}}, pam, dan


class R:
    def __init__(self, *vals): self.vals = list(vals)
    def random(self): return self.vals.pop(0) if self.vals else 0.99


def test_decide():
    w, pam, dan = _w()
    assert Q.decide(dan, pam, "wash his hands", "yes", w, R(0.9))[0] == "comply"
    assert Q.decide(dan, pam, "wash his hands", "no", w)[0] == "refuse"
    w2, pam2, liar = _w(["dishonest", "stubborn", "lazy"])
    assert Q.decide(liar, pam2, "wash his hands", "yes", w2, R(0.1))[0] == "false_comply"
    assert Q.decide(liar, pam2, "wash his hands", "unclear", w2, R(0.1, 0.1))[0] == "false_comply"


def test_comply_makes_a_one_off_with_a_task(monkeypatch):
    w, pam, dan = _w()
    made = []
    monkeypatch.setattr("social.contracts.create", lambda world, parties, terms, **k: made.append(terms) or
                        {"id": "k1", "terms": [dict(t, id="term_1") for t in terms]})
    assert Q.handle(w, pam, dan, "wash his hands", "yes", rng=R(0.9)) == "comply"
    assert made and made[0][0]["asked_by"] == "p" and made[0][0]["lapse_s"] == Q.DUE_S
    assert "false_comply_by" not in made[0][0]
    assert dan["requests_log"][-1]["choice"] == "comply" and pam["requests_log"][-1]["dir"] == "out"


def test_false_comply_is_a_recorded_lie(monkeypatch):
    w, pam, dan = _w(["dishonest", "stubborn", "lazy"])
    monkeypatch.setattr("social.contracts.create", lambda world, parties, terms, **k:
                        {"id": "k1", "terms": [dict(t, id="term_1") for t in terms]})
    assert Q.handle(w, pam, dan, "wash his hands", "yes", rng=R(0.1)) == "false_comply"
    assert dan["requests_log"][-1]["choice"] == "false_comply"
    assert pam["requests_log"][-1]["choice"] == "comply"                      # she can't tell
    assert dan["active_lies"][-1]["question_type"] == "request"
    assert "no intention" in dan["cognition"]["staged_knowledge"][-1]


def test_refused_and_lapsed_noticed(monkeypatch):
    w, pam, dan = _w()
    monkeypatch.setattr("brain.memory.store_memory", lambda *a, **k: None)
    monkeypatch.setattr("systems.grievances.add_grievance", lambda *a, **k: None)
    assert Q.handle(w, pam, dan, "wash his hands", "no") == "refuse"
    assert pam["relationships"]["d"]["resentment"] > 0 and "refused" in pam["cognition"]["staged_knowledge"][-1]
    Q.on_lapsed(w, dan, {"asked_by": "p", "obligation": "wash his hands", "false_comply": True, "contract_id": None})
    assert "didn't" in pam["cognition"]["staged_knowledge"][-1]


def test_agreement_entry_for_a_false_yes_has_no_task(monkeypatch):
    import systems.agreements as A
    monkeypatch.setattr("systems.expectations.synthesize_expectation", lambda *a, **k: {})
    w, pam, dan = _w()
    k = {"id": "k1", "created_tick": 1000, "parties": ["p", "d"], "title": "Pamela asked: wash his hands",
         "terms": [{"id": "t1", "responsible_party": "d", "obligation": "wash his hands", "asked_by": "p",
                    "lapse_s": 3600, "false_comply_by": "d"}]}
    monkeypatch.setattr(A, "_in_force", lambda world: [k])
    A.sync(w)
    mine = [a for a in dan["agreements"] if a["mine"]][0]
    assert mine["false_comply"] and mine["expectation_id"] is None
