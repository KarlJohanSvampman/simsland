"""Trying someone who doesn't answer: a short follow-up, then stop, then try again hours later (the user, 2026-12-15).
Run: python tests/test_contact_attempts.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.talk_scripts as TS
import systems.contact_attempts as CA
import cpl.participants as PART
import systems.conversation_interest as CI
import brain.cognition_scheduler as CS

told = []
CS.wake_character = lambda c, w, kind, data=None, **k: told.append((c["id"], kind, (data or {}).get("line", "")))
PART.channel_open = lambda world, b, m: False                     # phone off: nobody picks up
CI.check_conversation_interest = lambda *a, **k: (False, 0, "busy")


def P(i, n):
    return {"id": i, "name": n, "first_name": n.split()[0], "inbox": [], "memories": [], "relationships": {}}


reb, ant = P("reb", "Rebecca Carter"), P("ant", "Anthony Carter")
w = {"tick": 1000, "characters": {"reb": reb, "ant": ant}, "conversations": {}}
TS.enabled = lambda world: True

vms = []
for i in range(4):
    w["tick"] += 600
    TS.initiate(w, reb, ant, "call")
    vms = [m["body"] for m in ant["inbox"] if m["kind"] == "voicemail"]
assert len(vms) == 3, vms                                   # the 4th try isn't made
assert vms[0].startswith("Hi Anthony, it's Rebecca.") and "again" in vms[1].lower() and vms[1] != vms[2], vms
assert told and "3 times" in told[-1][2], told

# three hours after the last try: another round
w["tick"] += CA.RETRY_AFTER_S
TS.initiate(w, reb, ant, "call")
assert len([m for m in ant["inbox"] if m["kind"] == "voicemail"]) == 4

# a declined text still arrives as a text (not a "voicemail"), and a reply clears the count
CI.check_conversation_interest = lambda *a, **k: (False, 0, "busy")
w["tick"] += CA.RETRY_AFTER_S
TS.initiate(w, reb, ant, "text")
texts_in = [m for m in ant["inbox"] if m["kind"] == "text" and m.get("dir", "in") == "in"]
assert len(texts_in) == 1, ant["inbox"][-1]
from systems.inbox import on_line
on_line(w, {"id": "cv", "medium": "text", "participants": ["reb", "ant"]}, "ant", w["tick"], "Sorry, was asleep")
assert CA.unanswered(reb, "ant") == 0
print("all passed")
