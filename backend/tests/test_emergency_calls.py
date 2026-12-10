"""A 911 call is written out (AI or plain) and kept as a conversation between the caller and the dispatcher."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import emergency_calls as EC
from llm import emergency_call as LE


def _world():
    c = {"id": "a", "name": "Anthony Carter", "first_name": "Anthony", "age": 36, "x": 4, "y": 5, "building_id": "b1",
         "household_id": "h", "current_zone": "b1:kitchen", "emotion": "fearful", "stress": 70, "traits": ["anxious"]}
    return {"tick": 5000, "characters": {"a": c}, "buildings": {"b1": {"name": "12 Elm Street"}},
            "households": {"h": {"name": "The Carter Household", "building_id": "b1"}},
            "incidents": [{"id": "i1", "type": "fire", "participants": ["a"]}],
            "calls": [{"id": "call_1", "type": "fire", "caller": "a", "report": "There's a fire!", "tick": 5000,
                       "incident_id": "i1"}]}, c


def test_request_knows_who_where_what():
    w, c = _world()
    req = EC.request(w, c, w["calls"][0])
    assert req["where"].startswith("12 Elm Street") and "kitchen" in req["where"]
    assert req["responder"] == "the fire department" and req["caller"]["role"] == "involved"
    assert "There's a fire!" in LE._prompt(req) and "12 Elm Street" in LE._prompt(req)


def test_parse_ai_lines():
    text = "DISPATCHER: 911, what is your emergency?\nCALLER: My kitchen's on fire!\n**Dispatcher:** Address?\n" \
           "CALLER: 12 Elm Street.\n(sirens)\nDISPATCHER: Get everyone out now."
    lines = LE.parse(text)
    assert lines[0] == ("dispatcher", "911, what is your emergency?") and len(lines) == 5
    assert LE.parse("just some prose") is None


def test_kept_as_conversation(monkeypatch):
    w, c = _world()
    import systems.conversation_archive as CA
    monkeypatch.setattr("core.flow.wake_duty", lambda *a, **k: None)
    entry = EC.keep(w, w["calls"][0], EC.fallback(EC.request(w, c, w["calls"][0])))
    assert entry and entry["medium"] == "call" and entry["subject"] == "911 call: fire"
    assert entry["participants"] == ["a", EC.DISPATCHER_ID] and entry["lines"][0]["utterance"].startswith("911")
    assert c["conversation_log"][-1]["subject"] == "911 call: fire"
    assert entry["id"] not in (w.get("_conv_tag_queue") or [])          # not read into feelings and rumours
    assert w["calls"][0]["conversation_id"] == entry["id"]


def test_sweep_uses_ai_or_falls_back(monkeypatch):
    w, c = _world()
    monkeypatch.setattr("core.flow.wake_duty", lambda *a, **k: None)
    import systems.bg_llm as B
    done = {"911:call_1": [("dispatcher", "911, what is your emergency?"), ("caller", "Fire! Kitchen!"),
                           ("dispatcher", "Where are you?"), ("caller", "12 Elm Street")]}
    monkeypatch.setattr(B, "take", lambda k: (True, done.pop(k)) if k in done else (False, None))
    w["_pending_911"] = ["call_1"]
    EC.sweep(w)
    assert c["conversation_log"][-1]["lines"][1]["utterance"] == "Fire! Kitchen!" and not w["_pending_911"]
