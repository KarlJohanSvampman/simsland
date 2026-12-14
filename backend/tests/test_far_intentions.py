"""Someone they want to talk to who isn't here: the prompt says so, and that a call or a text reaches them.

Run:   python tests/test_far_intentions.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.conversation_acts as CA                      # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


w = {"tick": 1000, "characters": {}, "placed_items": {}}
reb = {"id": "reb", "name": "Rebecca Carter", "building_id": "h3", "inventory": [{"id": "p", "object_type": "phone"}],
       "social_intentions": [{"intention": "relationship_talk", "target_id": "ant", "strength": 0.7,
                              "reason": "you've been feeling distant"},
                             {"intention": "catch_up", "target_id": "rac", "strength": 0.2}]}
ant = {"id": "ant", "name": "Anthony Carter", "building_id": "work", "off_grid": True}
rac = {"id": "rac", "name": "Rachel Martinez", "building_id": "h2"}
for c in (reb, ant, rac):
    w["characters"][c["id"]] = c
CA._reach = lambda world, a, b: {"talking_range": a.get("building_id") == b.get("building_id")}

lines = CA._far_lines(reb, w, set())
check("a strong wish to talk with someone who's out: in the prompt, with a call or a text",
      len(lines) == 1 and "Anthony" in lines[0] and "phone_call" in lines[0] and "phone_send_text" in lines[0], lines)
check("a weak one isn't", not any("Rachel" in l for l in lines))
reb["inventory"] = []
lines = CA._far_lines(reb, w, set())
check("no phone: wait or go and find them", lines and "phone_call" not in lines[0] and "go and find them" in lines[0], lines)
ant.update(building_id="h3", off_grid=False)
check("they're here: nothing extra (the act for them covers it)", CA._far_lines(reb, w, set()) == [])

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
