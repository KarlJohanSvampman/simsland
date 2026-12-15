"""Computer activities at the home desktop, the new things to do online, and where drugs come from (2026-12-15)."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from systems.building_manager import build_world_geometry

w = {"tick": 100, "buildings": [{"id": "home", "template": "starter_house", "x": 25, "y": 0, "rotation": 0,
                                 "owner_household_id": "hh"}], "characters": {}, "households": {}, "props": [],
     "placed_items": {}, "calendar": {"hour": 15}}
build_world_geometry("default", w)
pc = next(p for p in w["props"] if p["template"] == "desk_computer_a")


def P(i, name, age, **kw):
    c = {"id": i, "name": name, "first_name": name.split()[0], "age": age, "household_id": "hh", "building_id": "home",
         "x": 28, "y": 4, "inventory": [], "traits": [], "relationships": {}, "cash": 200, "posture": "standing"}
    c.update(kw)
    return c


kid = P("kid", "Christopher Carter", 9)
dad = P("dad", "Anthony Carter", 40, traits=["hot_tempered"])
w["characters"] = {"kid": kid, "dad": dad}
w["households"] = {"hh": {"id": "hh", "name": "Carters", "home_id": "home", "building_ids": ["home"],
                          "members": ["kid", "dad"]}}

import brain.cognition_scheduler as CS
told = []
CS.wake_character = lambda c, world, reason, data=None, **k: told.append((c["id"], reason, data or {}))

from systems import personal_items as PI
assert PI.home_computer(kid, w) is pc and PI.has_computer(kid, w)

# the menu: a kid with no phone sees the computer now; the darknet is for grown-ups
kid["perception"] = {}
from brain.context_builder import build_available_actions
acts = build_available_actions(kid, w)
types = acts.get("action_types") if isinstance(acts, dict) else acts
assert "computer_game" in types and "computer_stream" in types and "computer_ai_generation" in types, types
assert "browse_darknet_market" not in types
dad["perception"] = {}
dtypes = build_available_actions(dad, w)
dtypes = dtypes.get("action_types") if isinstance(dtypes, dict) else dtypes
assert "browse_darknet_market" in dtypes and "computer_debate" in dtypes

# a game: walk to the desk first, then the game itself, logged once there
from systems.action_router import route_action
route_action(kid, w, {"type": "computer_game", "detail": "Minecraft"}, None, w["definitions"])
act = kid["activity"]
assert act["type"] == "interact" and act.get("then_action", {}).get("type") == "computer_game", act
assert not kid.get("screen_log")
kid["is_moving"] = False
from systems.activities import execute_activity
execute_activity(kid, w, act)
act = kid["activity"]
assert act["type"] == "computer_game" and act.get("computer_prop_id") == pc["id"], act
assert act["duration"] >= 3000, act["duration"]                # not 5 seconds
assert kid["screen_log"][-1]["app"] == "Games" and "Minecraft" in kid["screen_log"][-1]["what"], kid["screen_log"]
assert pc.get("occupied_by") == "kid"
from systems.occupancy import clear_stale_occupancy
clear_stale_occupancy(w)
assert pc.get("occupied_by") == "kid"                          # held while he plays

# dad wants the computer too: no phone, so he's told Christopher is on it
told.clear()
route_action(dad, w, {"type": "computer_videos"}, None, w["definitions"])
assert not dad.get("activity") and "Christopher is on the computer" in told[-1][2]["line"], told

# the new things to do, each with results
import systems.computer_activities as CA
random.seed(4)
dad["x"], dad["y"] = pc["x"], pc["y"] + 1
for kind, extra in (("computer_search_web", {"detail": "how to fix a leaking tap"}),
                    ("computer_download_media", {"detail": "a film"}),
                    ("computer_ai_generation", {"detail": "a picture of a dragon"}),
                    ("computer_stream", {"detail": "TickTack, a dance"}),
                    ("computer_debate", {"detail": "taxes"}),
                    ("computer_browse_web", {})):
    dad["activity"] = None
    kid["activity"] = None
    pc["occupied_by"] = None
    dad["posture"] = "sitting_seat"
    route_action(dad, w, dict({"type": kind}, **extra), None, w["definitions"])
    a = dad.get("activity") or {}
    if a.get("then_action"):
        dad["is_moving"] = False
        execute_activity(dad, w, a)
        a = dad["activity"]
    assert a.get("type") == kind and a.get("screen_results", {}).get("summary"), (kind, a)
assert any(k["summary"].endswith("(how to)") for k in dad["knowledge"])
assert dad["media_library"] and dad["creations"][-1]["kind"] == "image"
assert dad["channels"]["ticktack"]["posts"] == 1 and dad["online_debates"][-1]["topic"] == "taxes"
assert CA.search_category("best price on a vacuum") == "product"

# Facetube: real posts by people they know, seen
from systems.social_media import create_post
dad["relationships"] = {"kid": {}}
post = create_post(kid, w, "I beat level 10!!")
res = CA.facetube(dad, w, {"type": "computer_social_media"})
assert any("level 10" in x for x in res["items"]) and "dad" in post["views"], res

# drugs: hooked and no contact -> one turns up sooner or later; calling them = a handover within the hour
import systems.drug_contacts as DC
dad["addictions"] = {"cocaine": {"usages": 12, "severity": 3, "last_used_sim_time": 0}}
r = random.Random(1)
for _ in range(500):
    if DC.maybe_find_contact(dad, w, rng=r):
        break
assert dad.get("drug_contacts"), "a hooked adult finds a dealer"
lines = DC.context_lines(dad, w)
assert lines and "call_dealer" in lines[0]
cid = dad["drug_contacts"][0]["id"]
w["deliveries"] = []
PI.add_cash(dad, 500)
res = DC.call(dad, w, cid, "coke", rng=r)
assert PI.wallet_cash(dad) < 500
assert res["ok"] and w["deliveries"][-1]["buyer_id"] == "dad", res
assert w["deliveries"][-1]["arrival_tick"] - w["tick"] <= 75 * 60
assert any(p.get("how") == "dealer" for p in dad.get("purchases") or [])
# a kid's never finds one
kid["addictions"] = {"cannabis": {"usages": 9, "severity": 3}}
assert DC.maybe_find_contact(kid, w, rng=random.Random(0)) is None
# the darknet always has something
w["darknet_listings"] = []
DC.ensure_darknet_vendors(w, rng=r)
assert sum(1 for l in w["darknet_listings"] if l["category"] == "drugs") >= 4
from systems.darknet import order_darknet_listing
PI.add_cash(dad, 1000)
lst = w["darknet_listings"][0]
out = order_darknet_listing(dad, w, lst["id"])
assert out["ok"] and out["result"] == "delivery_scheduled", out

# worry relief: the kid games rather than journals
import systems.worry_relief as WR
picks = [WR._candidates(kid, w, "distract")[0] for _ in range(200)]
assert picks.count("play_computer_game") > 40, picks.count("play_computer_game")
print("all passed")
