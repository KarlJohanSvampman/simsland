"""Ultimatums: in effect once told; counted by what's done; the subject's answer; what failing costs."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from systems import conditional_demands as CD


def world():
    return {"tick": 1_000_000, "calendar": {"year": 2026, "month": 12, "day": 17, "hour": 12, "minute": 0,
                                            "minute_of_day": 720, "weekday": "thursday"},
            "households": {"h": {"id": "h", "members": ["mom", "kid", "dad"], "home_id": "house", "building_ids": ["house"]}},
            "props": [{"id": "tv1", "name": "TV", "template": "tv_flatscreen", "building_id": "house"},
                      {"id": "pc1", "name": "desk computer a", "template": "desk_computer", "building_id": "house"}],
            "social_contracts": {}, "placed_items": {}}


def char(cid, name, age, **kw):
    c = {"id": cid, "name": name, "age": age, "sex": "female" if cid == "mom" else "male", "household_id": "h",
         "building_id": "house", "x": 5, "y": 5, "inventory": [], "closet": [], "worn": {}, "relationships": {}}
    c.update(kw)
    return c


def knows(c, text):
    return any(text in k for k in (c.get("cognition") or {}).get("staged_knowledge") or [])


w = world()
mom = char("mom", "Rebecca Carter", 34, dependents=["kid"])
kid = char("kid", "Christopher Carter", 14, parents=["mom", "dad"])
dad = char("dad", "Anthony Carter", 36, x=40)
w["characters"] = {"mom": mom, "kid": kid, "dad": dad}

# reading it
p = CD.parse("clean your room; 3 times; by Sunday; or no TV for a week", w, mom, kid)
assert p["condition"]["kind"] == "activity" and "dust_and_wipe" in p["condition"]["activities"], p
assert p["times"] == 3 and p["expires_tick"] > w["tick"] + 2 * 86400
assert p["stakes"][0]["kind"] == "prop" and p["stakes"][0]["prop_id"] == "tv1", p["stakes"]
p2 = CD.parse("say you're sorry to Anthony or I'm taking back the jacket", w, mom, kid)
assert p2["condition"]["kind"] == "sorry" and p2["condition"]["target_id"] == "dad"
p3 = CD.parse("show up to family dinner every day this week or you're grounded", w, mom, kid)
assert p3["condition"]["kind"] == "expectation" and p3["times"] >= 2 and p3["stakes"][0]["kind"] == "grounding"
print("parse ok")

# told in person: in effect at once; they comply -> on their to-do list
d = CD.route(mom, w, "issue_ultimatum", {"target": "kid", "about": "clean your room; 3 times; by Sunday; or no TV for a week"})
assert d["state"] == "active" and knows(kid, "ultimatum")
CD.route(kid, w, "respond_to_ultimatum", {"target": "Rebecca", "about": "comply"})
eid = d["expectation_id"]
assert d["response"] == "comply" and eid in kid["expectations"] and "ultimatum" in kid["expectations"][eid]["label"]
assert "Rebecca's ultimatum to you" in CD.prompt_line(kid, w) and "Your ultimatum to Christopher" in CD.prompt_line(mom, w)
# counted once a day
CD.on_activity_finished({"character_id": "kid", "activity_type": "dust_and_wipe"}, w)
CD.on_activity_finished({"character_id": "kid", "activity_type": "vacuum"}, w)
assert d["done"] == 2                                   # two different chores the same day
CD.on_activity_finished({"character_id": "kid", "activity_type": "vacuum"}, w)
assert d["done"] == 2                                   # the same one again doesn't count twice in a day
w["calendar"]["day"] = 18
CD.on_activity_finished({"character_id": "kid", "activity_type": "vacuum"}, w)
assert d["state"] == "met" and eid not in kid["expectations"] and knows(mom, "has done what your ultimatum asked")
print("met ok")

# not told: not in effect, until it's said
w["calendar"]["day"] = 17
d2 = CD.route(mom, w, "issue_ultimatum", {"target": "Anthony", "about": "go to work every day this week or the deal is off"})
assert d2["state"] == "unannounced" and knows(mom, "isn't in effect")
CD.on_activity_finished({"character_id": "dad", "activity_type": "vacuum"}, w)
CD.on_speech({"character_id": "mom", "target_id": "dad", "utterance": "We need to talk.", "medium": "call"}, w)
assert d2["state"] == "active" and knows(dad, "ultimatum")
dad["off_grid"], dad["off_grid_reason"] = True, "work"
CD.sweep(w)
assert d2["done"] == 1
CD.route(mom, w, "withdraw_ultimatum", {"target": "Anthony"})
assert d2["state"] == "withdrawn" and knows(dad, "dropped the ultimatum")
print("inform ok")

# failing: the TV is off limits
d3 = CD.route(mom, w, "issue_ultimatum", {"target": "kid", "about": "do the dishes; twice; by tomorrow; or no TV for a week"})
CD.route(kid, w, "respond_to_ultimatum", {"target": "Rebecca", "about": "no way"})
assert d3["response"] == "defy" and knows(mom, "isn't going along")
w["tick"] = d3["expires_tick"] + 1
CD.sweep(w)
assert d3["state"] == "failed" and CD.prop_banned(kid, w, "tv1")
assert "not allowed to use the TV" in CD.prompt_line(kid, w)
print("fail ok")

# sorry, and an item on loan taken back
jacket = {"id": "j1", "name": "Leather Jacket", "template_id": "jacket_leather", "slot": "outerwear", "owner_id": "mom",
          "loan": {"owner_id": "mom", "borrower_id": "kid"}}
kid["worn"]["outerwear"] = jacket
d4 = CD.route(mom, w, "issue_ultimatum", {"target": "kid", "about": "apologise to Anthony by tonight or I'm taking back the jacket"})
assert d4["stakes"][0]["kind"] == "item" and d4["stakes"][0]["item_id"] == "j1", d4["stakes"]
CD.on_speech({"character_id": "kid", "target_id": "mom", "utterance": "Sorry, mom"}, w)
assert d4["done"] == 0                                  # to Anthony, not to her
w["tick"] = d4["expires_tick"] + 1
CD.sweep(w)
assert d4["state"] == "failed" and kid["worn"]["outerwear"] is None and any(i["id"] == "j1" for i in mom["closet"])
print("item ok")

# stop doing it: doing it breaks it at once; a parent can ground a child
d5 = CD.route(mom, w, "issue_ultimatum", {"target": "kid", "about": "stop playing computer games; this week; or you're grounded"})
assert d5["condition"]["kind"] == "stop" and "play_computer_game" in d5["condition"]["activities"], d5["condition"]
CD.on_activity_started({"character_id": "kid", "activity_type": "play_computer_game"}, w)
assert d5["state"] == "failed"
assert any(k.get("contract_type") == "grounding" and k.get("subject_id") == "kid" for k in w["social_contracts"].values())
print("all passed")

# a banned TV can't be used
from systems.activities import execute_activity
kid["activity"] = {"type": "watch_tv", "target_id": "tv1", "phase": "using", "started_tick": w["tick"]}
w["tick"] = d3["ended_tick"] + 60
assert execute_activity(kid, w, kid["activity"]) is False and knows(kid, "not allowed to use the TV")
print("ban ok")
