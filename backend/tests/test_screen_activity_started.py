"""Device activities started without a phone/computer action are logged too (journal at a computer, doomscroll)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import systems.screen_activity as S

def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        raise SystemExit(1)

c = {"id": "kid", "x": 5, "y": 5, "building_id": "h", "activity": {"type": "journal", "reason": "write about my day"}}
w = {"tick": 100, "characters": {"kid": c}, "props": [{"id": "pc1", "template": "desktop_computer", "x": 5, "y": 6, "building_id": "h"}]}
r = S.on_activity_started({"character_id": "kid", "activity_type": "journal", "target_id": "pc1"}, w)
check("journal at a computer is logged", r and r["app"] == "Diary" and c["screen_log"][-1]["what"] == "writing in their journal")
check("... with their words", c["screen_log"][-1]["in_their_words"] == "write about my day")

c2 = {"id": "k2", "x": 1, "y": 1, "building_id": "h", "activity": {"type": "journal"}}
w2 = {"tick": 5, "characters": {"k2": c2}, "props": [{"id": "d", "template": "desk", "x": 1, "y": 1, "building_id": "h"}]}
check("journal on paper is not", S.on_activity_started({"character_id": "k2", "activity_type": "journal", "target_id": "d"}, w2) is None)

c3 = {"id": "a", "activity": {"type": "doomscroll"}}
w3 = {"tick": 7, "characters": {"a": c3}}
check("doomscroll is logged on the phone", S.on_activity_started({"character_id": "a", "activity_type": "doomscroll"}, w3)["device"] == "phone")
check("an action's own activity is left to after_route", S.on_activity_started({"character_id": "a", "activity_type": "phone_call"}, w3) is None)

# after_route on the same tick replaces the 'started' line instead of doubling it
c3["activity"] = {"type": "text_person"}
S.on_activity_started({"character_id": "a", "activity_type": "text_person"}, w3)
n = len(c3["screen_log"])
S.after_route(c3, w3, {"type": "text", "target_id": "zz", "message": "hi"})
check("no double line when an action started it", len(c3["screen_log"]) == n and c3["screen_log"][-1]["action"] == "text")
print("all passed")
