"""The leftovers from watching the sim (2026-12-15): a call isn't swallowed by a text thread; laundry goes to the
washing machine; a seat near a desk doesn't crash; repeatedly cancelled decisions go first. Run: python tests/test_outstanding_dec15.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import brain.cognition_scheduler as CS
told = []
CS.wake_character = lambda c, w, kind, data=None, **k: told.append((c["id"], kind, (data or {}).get("line", "")))

import systems.talk_scripts as TS
import systems.action_router as AR
import systems.phone_numbers as _PN
_PN.knows = lambda c, other_id, world=None: True      # numbers: tests/test_phone_numbers.py

# a text thread between them doesn't block a call; a call or a face-to-face talk does
w = {"tick": 10, "talk_scripts": {"cv_text": {"participants": ["a", "r"], "medium": "text"}}}
assert TS.active_between(w, "a", "r")["medium"] == "text"
assert TS.active_between(w, "a", "r", TS.LIVE_MEDIUMS) is None
w["talk_scripts"]["cv_talk"] = {"participants": ["a", "r"], "medium": "in_person"}
assert TS.active_between(w, "a", "r", TS.LIVE_MEDIUMS)["medium"] == "in_person"

# calling someone you're already talking to: told so, no phantom call
anth = {"id": "a", "x": 0, "y": 0, "inventory": [{"id": "ph", "object_type": "phone", "states": {"battery": 80}}]}
reb = {"id": "r", "first_name": "Rebecca"}
w.update(characters={"a": anth, "r": reb}, conversations={})
AR._require_phone = lambda c, world: c["inventory"][0]
AR._route_phone_call(anth, w, {"type": "phone_call", "target_id": "r"})
assert not anth.get("activity") and "already talking with Rebecca" in told[-1][2], told[-1]

# laundry on the basket -> the washing machine; a load running -> the chore goes
filled = []
AR._route_do_laundry_fill = lambda c, world, a: filled.append(a["target"])
import systems.wardrobe as WD
WD._laundry_running = lambda world, hh: False
dan = {"id": "d", "household_id": "h", "building_id": "b", "active_intentions": [{"type": "do_laundry"}]}
world = {"tick": 1, "households": {"h": {"id": "h"}}, "characters": {"d": dan},
         "props": [{"id": "basket", "template": "laundry_basket", "building_id": "b", "x": 1, "y": 1},
                   {"id": "wm", "template": "washing_machine", "building_id": "b", "x": 2, "y": 1}]}
AR._laundry_instead(dan, world)
assert filled == ["wm"], filled
WD._laundry_running = lambda world, hh: True
AR._laundry_instead(dan, world)
assert not dan["active_intentions"] and "already a load" in told[-1][2]

# decisions cancelled twice in a row go to the front of the queue
import brain.agent_loop as AL
assert AL.CANCELS_BEFORE_URGENT == 2
print("all passed")

# ── no made-up toys: what's really lying around ────────────────────────────────────────────────────────────────────
from systems import agreements as AG
from brain.context_builder import _sec_lying_around
assert AG.classify("Put away his toys after dinner.")[2] == ["put_away_items"]
chris = {"id": "c", "household_id": "h", "building_id": "home", "agreements": [
    {"obligation": "Put away his toys after dinner.", "activities": ["cook_recipe", "cook", "prepare_food"], "mine": True,
     "kind": "task", "cadence": "daily", "expectation_id": "e1", "status": "pending"}]}
alex = {"id": "a", "first_name": "Alexander", "household_id": "h", "inventory": []}
w = {"tick": 100, "calendar": {"year": 2026, "month": 12, "day": 15, "hour": 19}, "characters": {"c": chris, "a": alex},
     "households": {"h": {"id": "h", "home_id": "home", "building_ids": ["home"], "members": ["c", "a"]}},
     "placed_items": {"door1": {"id": "door1", "object_type": "door", "building_id": "home"}}}
assert "Nothing is lying around" in _sec_lying_around(chris, w)
AG.remap_activities(w)
assert chris["agreements"][0]["activities"] == ["put_away_items"]
import systems.expectations as EX
EX.satisfy_expectation = lambda c, eid, world: None
AG.excuse_clean_rooms(w)
assert chris["agreements"][0]["status"] == "kept" and "nothing lying around" in chris["agreements"][0]["how"]

# a real thing of Alexander's left out: it's named, and putting away gives it back to him
w["placed_items"]["car1"] = {"id": "car1", "name": "Toy Car", "owner_id": "a", "building_id": "home",
                             "room_id": "home:living_room_1", "location": "placed", "x": 3, "y": 3}
line = _sec_lying_around(chris, w)
assert "Alexander's Toy Car (in the living room)" in line, line
AR._occupy = lambda c, world, act: act
AR._route_put_away_items(chris, w, {"type": "put_away_items"})
assert "car1" not in w["placed_items"] and alex["inventory"][0]["id"] == "car1"
print("put away ok")

# ── doing things leaves things around: cooking -> packaging / a pan; a child playing -> their toy (to be put away) ──
import random as _r
from systems import litter as LT
assert [k for k, _ in LT.leftovers_for("cook_recipe")] == ["food_packaging", "dirty_pan"]
assert LT.leftovers_for("watch_tv") == []
kid = {"id": "k", "age": 6, "traits": [], "building_id": "home", "room_id": "home:living_room_1", "x": 4, "y": 4,
       "household_id": "h"}
w2 = {"tick": 5, "characters": {"k": kid}, "placed_items": {}, "props": [],
      "households": {"h": {"id": "h", "home_id": "home", "building_ids": ["home"], "members": ["k"]}}}
got = []
for i in range(20):
    got += LT.on_activity_finished({"character_id": "k", "activity_type": "play_with_toys"}, w2, rng=_r.Random(i))
assert got and all(g["litter"] == "toy" and g["owner_id"] == "k" for g in got)
assert AG.things_lying_around(w2, kid), "a toy left out is something to put away"
tidy = {"id": "t", "age": 40, "traits": ["organized", "disciplined"], "building_id": "home", "x": 1, "y": 1}
w2["characters"]["t"] = tidy
left = sum(len(LT.on_activity_finished({"character_id": "t", "activity_type": "cook"}, w2, rng=_r.Random(i))) for i in range(200))
messy = {"id": "m", "age": 40, "traits": ["lazy"], "building_id": "home", "x": 1, "y": 1}
w2["characters"]["m"] = messy
left_m = sum(len(LT.on_activity_finished({"character_id": "m", "activity_type": "cook"}, w2, rng=_r.Random(i))) for i in range(200))
assert left_m > 3 * left, (left, left_m)
print("leftovers ok")
