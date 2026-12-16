"""A turn tells a handful of agreements per person, not all of them (2026-12-16: 102 in Daniel's prompt)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from social import contracts as K

w = {"tick": 1000, "characters": {"d": {"id": "d", "name": "Daniel Martinez"}, "r": {"id": "r", "name": "Rachel Martinez"}},
     "social_contracts": {}}
for i in range(30):
    title = "Dinner Schedule" if i < 20 else f"Thing {i}"
    w["social_contracts"][f"k{i}"] = {"id": f"k{i}", "title": title, "parties": ["d", "r"], "state": "active",
                                      "created_tick": i, "terms": [{"obligation": f"do {i}", "responsible_party": "r"}]}
w["social_contracts"]["k1"]["state"] = "violated"
w["social_contracts"]["k1"]["title"] = "Quiet hours"
lines = K.context_lines(w, w["characters"]["d"], "r")
agreements = [l for l in lines if l.startswith("Agreement")]
assert len(agreements) == K.SHOWN_PER_PERSON, lines
assert "Quiet hours" in agreements[0] and "(violated)" in agreements[0]            # under strain first
assert sum("Dinner Schedule" in l for l in agreements) <= 1                          # one per title
assert lines[len(agreements)].startswith("(and ") and "more agreements with Rachel" in lines[len(agreements)]
print("all passed")
