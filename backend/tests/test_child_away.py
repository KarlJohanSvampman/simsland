"""A young child at a neighbour's: hungry -> sent home; alone there a while -> a parent is told to fetch them."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import systems.child_care as CC

def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        raise SystemExit(1)

kid = {"id": "kid", "name": "Alexander Carter", "age": 6, "age_group": "child", "household_id": "h1", "building_id": "b3",
       "body": {"hunger": 80}, "activity": {"type": "idle"}, "active_intentions": []}
dad = {"id": "dad", "name": "Anthony", "age": 36, "household_id": "h1", "building_id": "b1", "activity": {"type": "idle"},
       "relationships": {"kid": {"labels": ["parent"], "authority_over": True}}, "active_intentions": []}
nb = {"id": "nb", "name": "Margaret", "age": 28, "household_id": "h3", "building_id": "b3", "activity": {"type": "idle"}}
w = {"tick": 1000, "characters": {"kid": kid, "dad": dad, "nb": nb},
     "households": {"h1": {"home_id": "b1", "members": ["kid", "dad"]}, "h3": {"home_id": "b3", "members": ["nb"]}},
     "buildings": [{"id": "b3", "address": "3 Elm St"}]}
CC.tick_child_needs(w)
check("hungry at the neighbour's: told to go home", any(i["type"] == "go_home_to_eat" for i in kid["active_intentions"]))
check("not fetched yet (just got there)", not any(i["type"].startswith("fetch_child_") for i in dad["active_intentions"]))
w["tick"] += CC.ALONE_NOTICE_S + 10
CC.tick_child_needs(w)
f = [i for i in dad["active_intentions"] if i["type"] == "fetch_child_kid"]
check("alone there a while: dad is told to fetch him", f and "3 Elm St" in f[0]["reason"])
kid["building_id"] = "b1"
CC.tick_child_needs(w)
check("home again: the fetch is dropped", not any(i["type"] == "fetch_child_kid" for i in dad["active_intentions"]))
check("... and so is going home", not any(i["type"] == "go_home_to_eat" for i in kid["active_intentions"]))
kid9 = dict(kid, id="k9", age=10, building_id="b3", active_intentions=[], body={})
w["characters"]["k9"] = kid9
dad["relationships"]["k9"] = {"labels": ["parent"]}
w["tick"] += 10**5
CC.tick_child_needs(w)
check("a 10-year-old at a friend's isn't fetched", not any(i["type"] == "fetch_child_k9" for i in dad["active_intentions"]))
print("all passed")
