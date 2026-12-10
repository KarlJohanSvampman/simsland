"""Alarming sounds/lines cut through focus and noise and get thought about (home alone: flagged); hard-to-identify
sounds are vague and can't be placed; idle/talking characters turn toward what they hear."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import attention as A


def _world():
    a = {"id": "a", "name": "Ann", "x": 2, "y": 2, "building_id": "b", "room_id": "r", "household_id": "h"}
    return {"tick": 100, "characters": {"a": a}, "props": [], "ambient_sounds": [],
            "households": {"h": {"building_id": "b", "members": ["a", "z"]}}}, a


def test_speech_alarm():
    assert A.speech_alarm({"utterance": "Pass the salt.", "volume": "medium"}) == 0.0
    assert A.speech_alarm({"utterance": "Shit, that's hot!", "volume": "medium"}) >= 0.2
    assert A.speech_alarm({"utterance": "Ow! Help me!", "volume": "high"}) >= 0.7


def test_alarm_cuts_through_focus():
    w, a = _world()
    a["activity"] = {"type": "study"}
    dull, _ = A.adjust(a, w, 0.8)
    sharp, _ = A.adjust(a, w, 0.8, alarm=0.9)
    assert sharp > dull * 1.4


def test_traits_and_home_alone(monkeypatch):
    w, a = _world()
    assert A.sound_traits("toilet flushing") == (0.0, 0.95)
    assert A.sound_traits("gunshot")[0] == 1.0 and A.sound_traits("strange whine", "loud")[0] > 0.3
    assert A.home_alone(a, w)
    woke = []
    import brain.cognition_scheduler as CS
    monkeypatch.setattr(CS, "wake_character", lambda c, w, r, p=None, delay=0: woke.append(p["line"]))
    a["activity"] = {"type": "study"}
    assert A.consider(a, w, "s1", "You hear a crash.", 0.8, alarm=0.85)   # alarming: through the focus
    assert "home alone" in woke[-1]
    w["characters"]["z"] = {"id": "z", "building_id": "b"}
    assert not A.home_alone(a, w)


def test_attend_turns_idle_not_busy():
    w, a = _world()
    heard = [{"type": "ambient", "sound": "a thud", "x": 6, "y": 2, "clarity": 0.7, "alarm": 0.4, "direction": "east"},
             {"type": "ambient", "sound": "tap running", "x": 1, "y": 9, "clarity": 0.8, "alarm": 0.0, "direction": "south"}]
    t = A.attend(a, w, heard)
    assert t and (t["x"], t["y"]) == (6, 2)
    a.pop("attend_to")
    a["activity"] = {"type": "cook_recipe"}
    assert A.attend(a, w, heard) is None
    a["activity"] = {"type": "watch_tv"}
    assert A.attend(a, w, heard) is None                                  # not alarming enough to look away
    heard[0]["alarm"] = 0.9
    assert A.attend(a, w, heard)
    a["activity"] = None
    vague = [{"type": "ambient", "sound": "a noise you can't make out", "x": 6, "y": 2, "clarity": 0.29,
              "alarm": 0.4, "direction": None}]
    a.pop("attend_to")
    assert A.attend(a, w, vague) is None                                  # can't place it
