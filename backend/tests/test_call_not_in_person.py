"""A call or a text to someone you were just talking with face to face is its own conversation (the Comms tab)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from brain.conversations import get_or_create_conversation, find_conversation, _recently_ended

def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        raise SystemExit(1)

w = {"tick": 100, "conversations": {}, "characters": {"a": {"id": "a"}, "b": {"id": "b"}}}
talk = get_or_create_conversation(w, ["a", "b"])
text = get_or_create_conversation(w, ["a", "b"], medium="text")
check("a text while talking in person is its own thread", text["id"] != talk["id"] and text["medium"] == "text")
check("more texts join it", get_or_create_conversation(w, ["a", "b"], medium="text")["id"] == text["id"])
check("in-person lines stay in the in-person talk", get_or_create_conversation(w, ["a", "b"])["id"] == talk["id"])
check("find by medium", find_conversation(w, ["a", "b"], "call") is None and find_conversation(w, ["a", "b"], "text") is text)
talk["active"] = False
talk["last_update"] = 95
talk["end_reason"] = "ignored"
call = get_or_create_conversation(w, ["a", "b"], medium="call")
check("a call right after a talk ended doesn't reopen it", call["id"] != talk["id"] and call["medium"] == "call")
print("all passed")
