"""Activity focus/senses, room noise, step sounds (once / sustained), consider-tagged things waking the AI."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import attention as A


def _world():
    a = {"id": "a", "name": "Ann", "x": 2, "y": 2, "building_id": "b", "room_id": "living"}
    b = {"id": "b", "name": "Bob", "x": 3, "y": 2, "building_id": "b", "room_id": "living"}
    return {"tick": 100, "characters": {"a": a, "b": b}, "props": [], "ambient_sounds": []}, a, b


def test_activity_dulls_hearing():
    w, a, b = _world()
    calm, _ = A.adjust(a, w, 0.8)
    a["activity"] = {"type": "take_shower"}
    showering, why = A.adjust(a, w, 0.8)
    assert showering < calm * 0.5 and "take shower" in why


def test_noise_masks_quiet_speech():
    w, a, b = _world()
    quiet, _ = A.adjust(a, w, 0.7, "medium", "b")
    b["active_sound"] = {"sound": "vacuum cleaner", "volume": "high"}
    w["characters"]["c"] = {"id": "c", "x": 2, "y": 3, "building_id": "b", "room_id": "living",
                            "active_sound": {"sound": "vacuum cleaner", "volume": "high"}}
    noisy, why = A.adjust(a, w, 0.7, "medium", "b")
    assert A.room_loudness(w, a) > 0.3 and noisy < quiet * 0.5 and "noise" in why
    assert A.adjust(a, w, 0.7, "loud", "b")[0] > noisy                   # a yell cuts through


def test_step_sounds_once_and_sustained(monkeypatch):
    w, a, b = _world()
    emitted = []
    import brain.perception as P
    monkeypatch.setattr(P, "emit_ambient_sound", lambda w, x, y, s, v="medium", **k: emitted.append(s))
    a["activity"] = {"type": "wash_dishes", "phase": "using", "started_tick": 1}
    A.sweep(w)
    assert a["active_sound"]["sound"].startswith("tap running")
    a["activity"] = {"type": "use_toilet", "phase": "using", "started_tick": 5}
    A.sweep(w)
    assert "active_sound" not in a and not emitted
    a["activity"]["phase"] = "finishing"
    A.sweep(w)
    A.sweep(w)
    assert emitted == ["toilet flushing"]                                # once
    a["activity"] = None
    A.sweep(w)
    assert "active_sound" not in a


def test_consider_wakes_once_unless_absorbed(monkeypatch):
    w, a, b = _world()
    woke = []
    import brain.cognition_scheduler as CS
    monkeypatch.setattr(CS, "wake_character", lambda c, w, r, p=None, delay=0: woke.append((c["id"], r)))
    assert A.consider(a, w, "news:n1", "On the TV: x", 0.8)
    assert not A.consider(a, w, "news:n1", "On the TV: x", 0.8)          # once per item
    b["activity"] = {"type": "study"}
    assert not A.consider(b, w, "news:n1", "x", 0.9)                     # too absorbed
    assert not A.consider(a, w, "news:n2", "x", 0.1)                     # barely heard
    assert woke == [("a", "heard_notable")]


def test_template_override(monkeypatch):
    import systems.activities as ACT
    monkeypatch.setitem(ACT.ACTIVITIES, "read_book", dict(ACT.ACTIVITIES["read_book"], attention={"focus": 0.95}))
    w, a, b = _world()
    a["activity"] = {"type": "read_book"}
    assert A.profile(a)["focus"] == 0.95 and A.profile(a)["hearing"] == 0.2
