"""Walking to the same place again and again; stale "missing" memories (2026-12-16)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import brain.cognition_scheduler as CS
told = []
CS.wake_character = lambda c, world, reason, data=None, **k: told.append((c["id"], reason, data or {}))
import systems.action_router as AR

pat = {"id": "pat", "name": "Patrick Moore", "x": 0, "y": 0, "building_id": None}
alex = {"id": "alex", "name": "Alexander Carter", "x": 30, "y": 30, "building_id": None}
w = {"tick": 1000, "characters": {"pat": pat, "alex": alex}}
assert not AR._move_loop(pat, w, "alex")
w["tick"] += 60
assert not AR._move_loop(pat, w, "alex")
w["tick"] += 60
assert AR._move_loop(pat, w, "alex") and "You keep going to Alexander Carter" in told[-1][2]["line"]
# doing something in between resets it
for _ in range(2):
    w["tick"] += 60
    AR._move_loop(pat, w, "alex")
pat.pop("_move_log", None)                       # (route_action does this on any other action)
assert not AR._move_loop(pat, w, "alex")
# long apart isn't a loop
pat.pop("_move_log", None)
for _ in range(3):
    w["tick"] += AR.MOVE_LOOP_S + 1
    assert not AR._move_loop(pat, w, "alex")
# pacing between two rooms
rach = {"id": "r", "name": "Rachel"}
w["characters"]["r"] = rach
hits = []
for i in range(6):
    w["tick"] += 30
    hits.append(AR._move_loop(rach, w, "room:h:kitchen_0" if i % 2 == 0 else "room:h:living_room_4"))
assert any(hits), hits

# stale "missing": the toothbrush turned up -> the memory and the want to buy one go
import systems.item_fetch as IF
c = {"id": "r", "memories": [{"text": "I wanted to brush teeth but there's no toothbrush -- none of mine, none at home.",
                              "tags": ["missing_item"]}, {"text": "had dinner", "tags": []}],
     "persistent_desires": [{"type": "buy_item", "target": "toothbrush", "importance": 0.5},
                            {"type": "buy_item", "target": "razor", "importance": 0.5}]}
assert IF.resolve_missing(c, {"definitions": {}}, ["toothbrush"]) == 2
assert [m["text"] for m in c["memories"]] == ["had dinner"]
assert [d["target"] for d in c["persistent_desires"]] == ["razor"]
print("all passed")
