"""Whose number is in whose phone, asking for one, and calls to unknown numbers (2026-12-15)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import brain.cognition_scheduler as CS
told = []
CS.wake_character = lambda c, world, reason, data=None, **k: told.append((c["id"], reason, data or {}))


def P(i, name, hh, **kw):
    c = {"id": i, "name": name, "first_name": name.split()[0], "age": 35, "household_id": hh, "relationships": {},
         "inventory": [], "traits": [], "x": 0, "y": 0}
    c.update(kw)
    return c


anthony = P("char_a", "Anthony Carter", "carter", job={"company_id": "acme"})
rebecca = P("char_r", "Rebecca Carter", "carter")
rachel = P("char_ra", "Rachel Martinez", "martinez",
           relationships={"char_r": {"state": "friend", "friendship": 45}})
daniel = P("char_d", "Daniel Martinez", "martinez")
margaret = P("char_m", "Margaret Moore", "moore", job={"company_id": "acme"})
rebecca["relationships"]["char_ra"] = {"state": "close_friend", "friendship": 60}
rebecca["relationships"]["char_d"] = {"designation": "close_friend", "state": "acquaintance", "friendship": 100}
w = {"tick": 1000, "characters": {c["id"]: c for c in (anthony, rebecca, rachel, daniel, margaret)},
     "households": {}, "proposals": {}}

import systems.phone_numbers as PN
PN.seed_all(w)
assert PN.knows(anthony, "char_r", w)                     # family at home
assert PN.knows(anthony, "char_m", w)                     # coworker
assert not PN.knows(anthony, "char_ra", w)                # his wife's friend: not his
assert PN.knows(rebecca, "char_ra", w) and PN.knows(rachel, "char_r", w)
assert not PN.knows(margaret, "char_d", w)
assert not PN.knows(rebecca, "char_d", w)                 # the label says close friend; they're acquaintances
kid = P("char_k", "Alexander Carter", "carter", age=6, relationships={"char_ra": {"state": "friend", "friendship": 90}})
w["characters"]["char_k"] = kid
PN.seed(kid, w)
assert PN.knows(kid, "char_a", w) and not PN.knows(kid, "char_ra", w)

# a call to someone whose number you don't have doesn't go
import systems.action_router as R
R._require_phone = lambda c, world: {"location": "pocket"}
R._route_phone_call(anthony, w, {"type": "phone_call", "target": "char_ra"})
assert not anthony.get("activity") and "don't have Rachel's number" in told[-1][2]["line"], told[-1]
R._route_phone_send_text(anthony, w, {"type": "phone_send_text", "target": "char_ra", "message": "hi"})
assert "don't have Rachel's number" in told[-1][2]["line"]

# caller ID: a text from someone puts their number in your phone
from systems.inbox import record
record(w, margaret, "text", "in", "char_d")
assert PN.knows(margaret, "char_d", w)

# asking for someone else's number: Rebecca has Rachel's; she decides
told.clear()
res = PN.ask(w, anthony, rebecca, "Rachel")
assert res["ok"] and res["proposal_id"], res
pr = w["proposals"][res["proposal_id"]]
assert pr["chore_id"] == "number_of:char_ra"
from systems.proposals import respond
respond(rebecca, w, res["proposal_id"], "accept")
assert PN.knows(anthony, "char_ra", w) and PN.book(anthony)["char_ra"]["from"] == "char_r"
assert any("Rachel Martinez's number" in x for x in anthony["cognition"]["staged_knowledge"])

# asking someone who doesn't have it: told straight away, nothing pending
res = PN.ask(w, daniel, margaret, "Rebecca")
assert not res["ok"] and res.get("answered") == "doesnt_know", res
# asking for their own number, declined
res = PN.ask(w, daniel, margaret)
respond(margaret, w, res["proposal_id"], "decline")
assert not PN.knows(daniel, "char_m", w) and "wouldn't give you" in daniel["cognition"]["staged_knowledge"][-1]
# accepted: they swap numbers
res = PN.ask(w, daniel, anthony)
respond(anthony, w, res["proposal_id"], "accept")
assert PN.knows(daniel, "char_a", w) and PN.knows(anthony, "char_d", w)

# a dealer's number: only someone who has one can pass it on
import systems.drug_contacts as DC
res = PN.ask(w, rachel, rebecca, "someone who sells weed")
assert not res["ok"] and res.get("answered") == "doesnt_know"
d = DC.dealers(w)[0]
DC.learn(rebecca, w, d, "a guy at work")
res = PN.ask(w, rachel, rebecca, "do you know a dealer?")
assert res["ok"]
respond(rebecca, w, res["proposal_id"], "accept")
assert DC.knows(rachel, d["id"])

# the prompt line
line = PN.context_line(anthony, w)
assert "Rebecca Carter" in line and "ask_for_number" in line
print("all passed")
