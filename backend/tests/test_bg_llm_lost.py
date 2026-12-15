"""A background model job asked before a restart never comes back (the user, 2026-12-15: romances with no backstory).
Run: python -m pytest -q tests/test_bg_llm_lost.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import bg_llm                                    # noqa: E402
import systems.romances as R                                  # noqa: E402


def test_lost_key():
    assert bg_llm.lost("never-asked-123")
    with bg_llm._lock:
        bg_llm._inflight["k-running"] = {"t": 0}
    assert not bg_llm.lost("k-running")
    with bg_llm._lock:
        bg_llm._inflight.pop("k-running")


def test_backstory_asked_again_then_plain():
    r = {"id": "rom_x", "partners": ["a", "b"], "story": [], "log": [], "children": [], "stage": "married",
         "created_tick": 10, "needs_backstory": True, "_backstory_asked": True, "sides": {}}
    w = {"tick": 100, "characters": {}, "romances": {"rom_x": r}}
    R._take_backstory(w, r)
    assert r["needs_backstory"] and "_backstory_asked" not in r and r["_backstory_retried"]   # asked again
    r["_backstory_asked"] = True                                                             # ...and lost again
    try:
        R._take_backstory(w, r)
    except Exception:                                                                        # noqa: BLE001
        pass
    assert not r["needs_backstory"]                                                          # the plain one
