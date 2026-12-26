"""'Rebecca asked: nothing' is not an agreement (live 2026-12-26): the model fills the request / agreement in with
"nothing" when nobody asked for anything. None is made of it, and one already on record is ended.

Run inside the backend container:   python tests/test_nothing_agreements.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import brain.cognition_scheduler as cs
cs.wake_character = lambda *a, **k: None

from social import contracts as K
from systems import agreements as A, requests as R

for t in ("nothing", "Nothing.", "none", "N/A", "", None, "nothing specific", "no request", " - "):
    assert K.is_nothing(t), t
for t in ("wash his hands", "no shouting", "nothing but the dishes", "talk", "help", "not to make excuses", "know plans",
          "note the time", "do nothing rash"):
    assert not K.is_nothing(t), t


def P(i, name):
    return {"id": i, "name": name, "first_name": name.split()[0], "relationships": {}, "traits": [], "memories": [],
            "expectations": {}, "active_intentions": [], "agreements": []}


w = {"tick": 1000, "characters": {"r": P("r", "Rebecca Carter"), "p": P("p", "Patrick Moore")}, "social_contracts": {}}
pid = lambda n: {"Rebecca": "r", "Patrick": "p"}.get(n)
req = lambda what: {"asked_by": "Rebecca", "asked": "Patrick", "what": what, "answer": "yes"}

assert R.on_tagged(w, [req("nothing")], pid) == [] and not w["social_contracts"]
assert len(R.on_tagged(w, [req("wash his hands")], pid)) == 1 and len(w["social_contracts"]) == 1

old = K.create(w, ["r", "p"], [{"responsible_party": "p", "obligation": "nothing"}], title="Rebecca asked: nothing")
A.sync(w)
assert old["state"] == "terminated"
for c in w["characters"].values():
    assert [a["obligation"] for a in c["agreements"]] == ["wash his hands"], c["agreements"]
print("all passed")
