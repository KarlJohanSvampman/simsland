"""Spying, eavesdropping, phone codes, theft of unguarded things, snooping, the Intel view (the user, 2026-12-15).
Run: python tests/test_intel.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import brain.cognition_scheduler as CS
woken = []
CS.wake_character = lambda c, w, kind, data=None, **k: woken.append((c["id"], kind, data))

from systems import intel, spying, unguarded


def P(i, x, y, **kw):
    c = {"id": i, "name": i.title() + " Doe", "first_name": i.title(), "x": x, "y": y, "building_id": "h",
         "room_id": "h:kitchen_0", "traits": [], "relationships": {}, "memories": [], "inventory": [], "age": 30}
    c.update(kw)
    return c


def W(*people, placed=None):
    return {"tick": 1000, "characters": {p["id"]: p for p in people}, "conversations": {}, "placed_items": placed or {},
            "definitions": {"item_templates": {"smartphone_budget": {"base_price": 150}, "ring": {"base_price": 900},
                                               "mug": {"base_price": 4}}}}


# ── spying: what they did, who with, what was said, the phone code ──────────────────────────────────────────────────
spy = P("spy", 10, 10, traits=["observant", "secretive"])
tgt = P("tgt", 12, 10, inventory=[{"id": "ph", "object_type": "phone", "owner_id": "tgt", "states": {}}])
mate = P("mate", 13, 10)
w = W(spy, tgt, mate)
ok, why = spying.start(w, spy, "tgt", "spy")
assert ok, why
p = spy["intel"]["protocols"][-1]
assert p["kind"] == "spy" and p["entries"][0]["type"] == "saw" and p["entries"][0]["with_ids"] == ["mate"], p["entries"]

conv = {"id": "cv", "medium": "in_person", "participants": ["tgt", "mate"]}
spying.on_line(w, conv, "mate", "Did you tell her?")
spying.on_line(w, conv, "tgt", "Not yet. Don't say anything.")
heard = [e["text"] for e in p["entries"] if e["type"] == "heard"]
assert heard == ['Mate to Tgt: "Did you tell her?"', 'Tgt to Mate: "Not yet. Don\'t say anything."'], heard

random.seed(1)
spying.BASE_SPOT_PER_SWEEP = 0.0                        # not spotted while we test the code roll
for i in range(40):                                     # a few phone sessions in view
    tgt["activity"] = {"type": "phone_check", "interaction": "phone_check", "started_tick": 2000 + i}
    w["tick"] += 2
    spying.sweep(w)
assert intel.knows_code(spy, "tgt"), spy["intel"]["secrets"]
s = spy["intel"]["secrets"][0]
assert s["kind"] == "phone_code" and s["value"] == tgt["inventory"][0]["states"]["passcode"] and s["owner_name"] == "Tgt Doe"

# out of range: the protocol ends
tgt["x"] = 30
w["tick"] += 2
spying.sweep(w)
assert spy["activity"] is None and p["end_reason"] == "lost track of them", p["end_reason"]

# ── eavesdropping: only what's heard; spotted -> ends, the target knows ─────────────────────────────────────────────
tgt["x"] = 15
spy["x"] = 10
ok, _ = spying.start(w, spy, "tgt", "eavesdrop")
assert ok
p2 = spy["intel"]["protocols"][-1]
assert p2["kind"] == "eavesdrop" and not p2["entries"]
tgt["activity"] = {"type": "cook", "interaction": "cook"}
spying.sweep(w)
assert not [e for e in p2["entries"] if e["type"] == "saw"]   # nothing seen
spying.BASE_SPOT_PER_SWEEP = 10.0
spying.sweep(w)
assert spy["activity"] is None and "spotted" in p2["end_reason"]
assert tgt["relationships"]["spy"]["trust"] < 0 and any(k == "noticed_commotion" for i, k, d in woken if i == "tgt")

# too far to start
far = P("far", 40, 40)
w["characters"]["far"] = far
assert not spying.start(w, spy, "far", "spy")[0]

# ── theft: value and traits; one's own things are left alone; watched -> witnessed ─────────────────────────────────
assert unguarded.value({"template_id": "ring", "quantity": 1}, w) == 900
assert unguarded.value({"template_id": "mug", "quantity": 3}, w) == 12
assert unguarded.value({"object_type": "litter_food"}, w) == 0
thief = P("thief", 5, 5, traits=["dishonest", "greedy", "impulsive"])
saint = P("saint", 5, 5, traits=["honest", "trustworthy"])
owner = P("owner", 50, 50, room_id="h:bedroom_1")
ring = {"id": "ring1", "template_id": "ring", "name": "Gold Ring", "owner_id": "owner", "x": 5, "y": 5,
        "building_id": "h", "location": "placed"}
mug = {"id": "mug1", "template_id": "mug", "name": "Mug", "owner_id": "owner", "x": 5, "y": 5, "building_id": "h",
       "location": "placed"}
w2 = W(thief, saint, owner, placed={"ring1": ring, "mug1": mug})
hi = unguarded.take_chance(w2, thief, ring, "owner", [])
lo = unguarded.take_chance(w2, thief, mug, "owner", [])
st = unguarded.take_chance(w2, saint, ring, "owner", [])
seen = unguarded.take_chance(w2, thief, ring, "owner", [saint])
assert hi > lo and hi > st * 10 and seen < hi, (hi, lo, st, seen)
thief["relationships"]["owner"] = {"resentment": 80}
assert unguarded.take_chance(w2, thief, ring, "owner", []) > hi
unguarded._steal(w2, thief, ring, "owner", [saint])
assert "ring1" not in w2["placed_items"] and thief["inventory"][-1]["stolen_from"] == "owner"
assert any("saw Thief Doe take" in m["text"] for m in saint["memories"])

# ── a phone lying around: a snooping prompt; snooping with the code reads the messages and may find a secret ─────────
nosy = P("nosy", 5, 5, traits=["curious", "jealous"])
phone = {"id": "ph2", "object_type": "phone", "owner_id": "owner", "x": 5, "y": 5, "building_id": "h",
         "location": "placed", "states": {}}
owner["inbox"] = [{"kind": "text", "dir": "in", "from": "nosy", "body": "Where are you?"},
                  {"kind": "text", "dir": "out", "to": "nosy", "body": "Working late."}]
owner["secrets"] = [{"id": "s1", "content": "I'm seeing someone else", "category": "infidelity", "known_by": []}]
w3 = W(nosy, owner, placed={"ph2": phone})
assert unguarded._snoop_prompt(w3, nosy, phone, "owner")
assert "snoop_phone" in woken[-1][2]["summary"]
intel.learn(w3, nosy, "phone_code", "owner", intel.phone_code(phone), "watched them")
random.seed(3)
unguarded.SECRET_FIND_CHANCE = 1.0
ok, why = unguarded.snoop(w3, nosy, "owner")
assert ok, why
sp = nosy["intel"]["protocols"][-1]
assert sp["kind"] == "snoop" and any("Working late" in e["text"] for e in sp["entries"])
assert intel.knows(nosy, "secret", "owner") and "nosy" in owner["secrets"][0]["known_by"]
# the owner standing right there: no
owner.update(x=5, y=5, room_id=nosy["room_id"])
assert not unguarded.snoop(w3, nosy, "owner")[0]

v = intel.view(nosy, w3)
assert v["secrets"][0]["owner_name"] == "Owner Doe" and v["protocols"][0]["kind"] == "snoop"
print("all passed")
