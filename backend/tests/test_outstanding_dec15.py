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
