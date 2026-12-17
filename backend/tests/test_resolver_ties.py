"""Two of the same thing tie: the nearest. Different things tie: ask, by name."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from brain import action_resolver as R

aa = {"interactable_props": [
    {"id": "p1", "template": "ceiling_light", "distance": 6.0, "tags": ["light"], "interactions": ["examine"]},
    {"id": "p2", "template": "ceiling_light", "distance": 2.0, "tags": ["light"], "interactions": ["examine"]},
    {"id": "p3", "template": "floor_lamp", "distance": 1.0, "tags": ["light"], "interactions": ["examine"]}]}
c = {"id": "m", "x": 0, "y": 0}
w = {"characters": {}, "tick": 1}
r = R.resolve_target(c, w, "examine", "the ceiling light", aa)
assert r["id"] == "p2", r
aa2 = {"interactable_props": [
    {"id": "a", "template": "red_chair", "distance": 3, "tags": [], "interactions": ["sit"]},
    {"id": "b", "template": "blue_chair", "distance": 1, "tags": [], "interactions": ["sit"]}]}
r = R.resolve_target(c, w, "sit", "chair", aa2)
assert r["id"] is None and r["ambiguous"], r
act = {"type": "sit", "target_description": "chair"}
R.resolve_and_apply(c, w, act, aa2)
assert '"red chair"' in c["cognition"]["staged_knowledge"][-1] or '"blue chair"' in c["cognition"]["staged_knowledge"][-1]
print("all passed")
c2 = {"id": "m2", "x": 0, "y": 0}
R.resolve_and_apply(c2, {"characters": {}, "tick": 1, "buildings": []}, {"type": "move", "target_description": "towards the bus stop"}, {})
assert "visit_place" in c2["cognition"]["staged_knowledge"][-1], c2
print("bus ok")
