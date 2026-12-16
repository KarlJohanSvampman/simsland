"""Front doors that lock, keys, letting someone in; kids can't buy online (2026-12-16)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import brain.cognition_scheduler as CS
told = []
CS.wake_character = lambda c, world, reason, data=None, **k: told.append((c["id"], reason, data or {}))

from systems.building_manager import build_world_geometry
w = {"tick": 100, "buildings": [{"id": "home", "template": "starter_house", "x": 25, "y": 0, "rotation": 0,
                                 "owner_household_id": "hh"}], "characters": {}, "props": [], "placed_items": {},
     "households": {"hh": {"id": "hh", "name": "The Carter Household", "home_id": "home", "building_ids": ["home"],
                           "members": ["mom", "kid"]}}}
build_world_geometry("default", w)
from systems import privacy as PV
PV._sync_doors(w)
door = next(i for i in w["placed_items"].values() if i.get("front_door_of") == "home")


def P(i, name, age, hh="hh", **kw):
    c = {"id": i, "name": name, "first_name": name.split()[0], "age": age, "household_id": hh, "inventory": [],
         "x": door["x"] + 1, "y": door["y"], "building_id": None}
    c.update(kw)
    return c


from systems.personal_items import make_house_key
mom = P("mom", "Rebecca Carter", 34)
mom["inventory"].append(make_house_key(home_id="hh", building_id="home", owner_id="mom"))
kid = P("kid", "Alexander Carter", 6)                 # no key
pat = P("pat", "Patrick Moore", 29, hh="moore")
w["characters"] = {"mom": mom, "kid": kid, "pat": pat}

import systems.house_locks as HL
assert not HL.is_locked(w, "home") and HL.can_enter(pat, w, "home")      # unlocked: anyone walks in

# locking: from the doorstep with a key; not from across town; a visitor has no key
ok, line = HL.lock_action(mom, w, True)
assert ok and HL.is_locked(w, "home") and door["object_type"] == "door_locked", line
far = dict(P("mom2", "Rebecca Carter", 34), inventory=list(mom["inventory"]), x=door["x"] + 50)
assert not HL.lock_action(far, w, False)[0]

# locked: the keyholder unlocks and goes in; a visitor is stopped and told to ring
told.clear()
assert not HL.can_enter(pat, w, "home") and pat.get("_locked_out") and "locked" in told[-1][2]["line"]
assert not HL.can_enter(kid, w, "home") and "don't have your key" in told[-1][2]["line"]
pat["target_x"], pat["target_y"] = 30, 5
# whoever hears the bell is told the door is locked
assert "unlock_door" in HL.door_signal_note(w, w["households"]["hh"])
# someone inside unlocks: the waiting visitor gets word and goes in
mom["building_id"] = "home"
ok, _ = HL.lock_action(mom, w, False)
assert ok and not HL.is_locked(w, "home") and not pat.get("_locked_out") and not kid.get("_locked_out")
assert any("unlocked the door" in x for x in pat["cognition"]["staged_knowledge"])
# keyholder: unlocks on the way in
HL.set_locked(w, "home", True)
assert HL.can_enter(mom, w, "home") and not HL.is_locked(w, "home")

# leaving: the last one out locks up, not with family still inside
import systems.movement as MV
kid["building_id"] = "home"
mom["building_id"] = "home"
import systems.personal_items as PI
MV._auto_lock_on_exit(mom, w)
assert not HL.is_locked(w, "home"), "kid still home"
kid["building_id"] = None
MV._auto_lock_on_exit(mom, w)
assert HL.is_locked(w, "home"), "last one out"

# kids can't buy online
from systems import purchases as PU
assert PU.refuse_minor(kid, w) and not PU.refuse_minor(mom, w)
from systems.subscriptions import subscribe_household
assert subscribe_household(w, w["households"]["hh"], "anything", by=kid) is None
from systems.darknet import order_darknet_listing
assert order_darknet_listing(kid, w, "x")["reason"] == "too_young"
from systems.investments import buy_stock
assert buy_stock(kid, w, "ACME", 50) == 0
from systems.insurance import enroll
assert enroll(kid, w, "basic") is False and not kid.get("insurance")
print("all passed")
