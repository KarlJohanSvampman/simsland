"""One live voice conversation at a time (2026-12-16)."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import systems.incidental_speech as IS
said = []
IS.fire_incidental = lambda c, kind, text, world, target_id=None: said.append((c["id"], text))
import systems.talk_scripts as TS
finished = []
TS._finish = lambda world, entry, reason: (finished.append((entry["conv_id"], reason)),
                                           (world.get("talk_scripts") or {}).pop(entry["conv_id"], None))

from systems import voice_channels as VC


def P(i, name, **kw):
    c = {"id": i, "name": name, "first_name": name.split()[0], "relationships": {}, "age": 35}
    c.update(kw)
    return c


reb = P("reb", "Rebecca Carter")
ant = P("ant", "Anthony Carter")
kid = P("kid", "Alexander Carter", age=6)
sal = P("sal", "Sally Seller")
ra = P("ra", "Rachel Martinez")
reb["relationships"] = {"kid": {"kinship": "parent"}, "ant": {"kinship": "spouse"}, "ra": {"state": "friend", "friendship": 50}}
w = {"tick": 100, "characters": {c["id"]: c for c in (reb, ant, kid, sal, ra)}, "conversations": {}, "talk_scripts": {}}


def live(cid, a, b, medium):
    w["talk_scripts"][cid] = {"conv_id": cid, "participants": [a, b], "medium": medium, "status": "playing"}


# who's calling: their child pulls them away far more than a stranger
assert VC.caller_kind(reb, "kid", w) == "child" and VC.caller_kind(reb, "ant", w) == "partner"
assert VC.caller_kind(reb, "sal", w) == "stranger"

# talking to Rachel in the room; a stranger calls -> mostly let it ring; her child calls -> mostly takes it
live("c1", "reb", "ra", "in_person")
r = random.Random(3)
taken = sum(VC.takes_call(w, reb, sal, w["talk_scripts"]["c1"], r)[0] for _ in range(200))
taken_kid = sum(VC.takes_call(w, reb, kid, w["talk_scripts"]["c1"], r)[0] for _ in range(200))
assert taken < 40 and taken_kid > 140, (taken, taken_kid)

# not taken: a missed call, the excuse given, the talk goes on
r = random.Random(0)
while True:
    ok = VC.incoming_call(w, reb, sal, rng=r)
    if not ok:
        break
    live("c1", "reb", "ra", "in_person")
assert reb.get("_call_busy_excuse") == "in the middle of a conversation" and "c1" in w["talk_scripts"]
# taken: "Sorry -- I have to take this", the talk in the room ends, Rachel notes it
finished.clear(); said.clear()
assert VC.incoming_call(w, reb, kid, rng=random.Random(1))
assert finished == [("c1", "took a call")] and said[-1] == ("reb", "Sorry -- I have to take this.")
assert any("took a call" in x for x in ra["cognition"]["staged_knowledge"])

# on a call: a second caller gets the busy line; someone in the room waits; she can't start one in the room
live("c2", "reb", "kid", "call")
assert not VC.incoming_call(w, reb, ant) and reb["_call_busy_excuse"] == "already on another call"
said.clear()
assert VC.blocks_in_person(w, ant, reb) == "they're on a call" and said[-1] == ("reb", "Hang on, I'm on the phone.")
assert VC.blocks_in_person(w, reb, ra) == "on a call"
# ...but the one she's on the call with isn't blocked by it
assert VC.blocks_in_person(w, reb, kid) is None and VC.incoming_call(w, reb, kid)

# texting while someone in the room talks to you: allowed, noticed
w["talk_scripts"].clear()
live("c3", "ant", "ra", "in_person")
before = float((ra["relationships"].get("ant") or {}).get("respect") or 0)
assert VC.rude_to_text_now(w, ant) is ra
assert ra["relationships"]["ant"]["respect"] < before
assert VC.rude_to_text_now(w, sal) is None
print("all passed")
