"""Kinship the family tree implies but generation never stamped (live 2026-12-16: Rebecca had none with her sons)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from systems.family import infer_missing_kinship


def C(i):
    return {"id": i, "name": i.title(), "relationships": {}}


ch = {k: C(k) for k in ["anthony", "rebecca", "chris", "alex", "rachel", "pamela", "daniel"]}


def k(a, b, x):
    ch[a]["relationships"].setdefault(b, {})["kinship"] = x


k("anthony", "chris", "parent"); k("chris", "anthony", "child"); k("anthony", "alex", "parent"); k("alex", "anthony", "child")
k("anthony", "rebecca", "spouse"); k("rebecca", "anthony", "spouse")
k("rachel", "pamela", "parent"); k("pamela", "rachel", "child"); k("daniel", "rachel", "parent"); k("rachel", "daniel", "child")
w = {"characters": ch}
infer_missing_kinship(w)
g = lambda a, b: ch[a]["relationships"].get(b, {}).get("kinship")
assert g("rebecca", "chris") == "parent" and g("alex", "rebecca") == "child"
assert g("chris", "alex") == "sibling" and g("alex", "chris") == "sibling"
assert g("daniel", "pamela") == "grandparent" and g("pamela", "daniel") == "grandchild"
assert g("anthony", "rebecca") == "spouse"                 # what was there stays
assert not infer_missing_kinship(w)                         # once
print("all passed")
