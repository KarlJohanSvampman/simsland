"""Waking someone only when it can't wait (the user, 2026-12-15). Run: python -m pytest -q tests/test_waking.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.waking as WK                                   # noqa: E402


def _w(kid_age=6):
    kid = {"id": "k", "name": "Alexander Carter", "first_name": "Alexander", "age": kid_age, "room_id": "h:bed"}
    mum = {"id": "m", "name": "Rebecca Carter", "first_name": "Rebecca", "age": 34, "room_id": "h:bed",
           "activity": {"type": "sleep"}, "posture": "lying"}
    return {"tick": 100, "characters": {"k": kid, "m": mum}}, kid, mum


def test_urgent(monkeypatch):
    w, kid, mum = _w()
    monkeypatch.setattr(WK, "_carer_of", lambda world, p, c: True)
    assert WK.urgent(w, kid, mum, "there's smoke in the kitchen")[0]
    assert WK.urgent(w, kid, mum, "I had a nightmare")[0]                     # a small child, scared
    assert not WK.urgent(w, kid, mum, "can we talk about my Pictionary game?")[0]
    w2, teen, mum2 = _w(15)
    assert not WK.urgent(w2, teen, mum2, "I'm hungry")[0]                     # a teen can get a snack
    assert WK.urgent(w2, teen, mum2, "Grandpa fell and he's bleeding")[0]


def test_not_urgent_is_refused(monkeypatch):
    w, kid, mum = _w(9)
    monkeypatch.setattr("systems.social.why_cant_talk", lambda t: "asleep")
    monkeypatch.setattr("brain.cognition_scheduler.wake_character", lambda *a, **k: None)
    woken = []
    monkeypatch.setattr("systems.occupancy.interrupt_activity", lambda c, world, reason=None: woken.append(reason))
    monkeypatch.setattr(WK, "_carer_of", lambda world, p, c: False)
    assert not WK.wake(w, kid, mum, "let's discuss my hobby")
    assert not woken and "can wait" in kid["cognition"]["staged_knowledge"][-1]
    monkeypatch.setattr("systems.woken.note", lambda *a, **k: None)
    monkeypatch.setattr("systems.pestering.note", lambda *a, **k: 0)
    assert WK.wake(w, kid, mum, "the kitchen is on fire")
    assert woken and "woke them up" in woken[0]
