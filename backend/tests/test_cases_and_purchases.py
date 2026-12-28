"""Missing things -> search, ask, report; the investigation; insurance claims and sales calls; decisions on hold;
shopping online; the Purchases and Emergencies views (the user, 2026-12-15). Run: python tests/test_cases_and_purchases.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import brain.cognition_scheduler as CS
woken = []
CS.wake_character = lambda c, w, kind, data=None, **k: woken.append((c["id"], kind, data))

from systems import missing_items as MI, investigations as INV, insurance_market as IM, pending_decisions as PD
from systems import online_shopping as OS, purchases as PU, emergencies_view as EV
import systems.house_search as HS
import systems.action_router as AR

AR._route_move = lambda c, w, a: None                         # walking isn't what's tested


def P(i, x=5, y=5, **kw):
    c = {"id": i, "name": i.title() + " Doe", "first_name": i.title(), "x": x, "y": y, "building_id": "h",
         "room_id": "h:kitchen_0", "traits": [], "relationships": {}, "memories": [], "inventory": [], "age": 35,
         "household_id": "hh"}
    c.update(kw)
    return c


DEFS = {"item_templates": {"ring": {"base_price": 400}},
        "company_templates": {"meridian_insurance": {"name": "Meridian", "insurance_terms": {"claim_pay_pct": 1.0,
                              "deny_pct": 0.0, "half_pct": 0.0, "deductible": 0, "sales_per_week": 1}},
                              "northstar_insurance": {"name": "Northstar"}},
        "service_templates": {"insurance_home_meridian": {"category": "insurance_home", "provider_company_id": "meridian_insurance",
                                                          "weekly_cost": 35, "payout_max": 50000, "name": "Meridian HomeGuard"},
                              "insurance_home_northstar": {"category": "insurance_home", "provider_company_id": "northstar_insurance",
                                                           "weekly_cost": 20, "payout_max": 30000, "name": "Northstar Home Shield"}}}


def W(*people):
    w = {"tick": 1000, "characters": {p["id"]: p for p in people}, "placed_items": {}, "incidents": [], "calls": [],
         "conversations": {}, "definitions": DEFS, "calendar": {"year": 2026},
         "households": {"hh": {"id": "hh", "members": [p["id"] for p in people if p.get("household_id") == "hh"],
                               "wealth": 100, "subscriptions": {}}},
         "market": {"catalog": {"ring": {"type": "item", "name": "Gold Ring", "category": "jewelry", "current_price": 400},
                                "laptop_basic": {"type": "item", "name": "Basic Laptop", "category": "electronics", "current_price": 600},
                                "insurance_home_northstar": {"type": "service", "name": "Northstar Home Shield", "category": "insurance_home",
                                                             "provider_company_id": "northstar_insurance", "weekly_cost": 20, "current_price": 20}}}}
    return w


# ── noticing, searching: found in another room ──────────────────────────────────────────────────────────────────────
ann = P("ann")
w = W(ann)
ring = {"id": "r1", "template_id": "ring", "name": "Gold Ring", "owner_id": "ann", "location": "placed", "x": 5, "y": 5,
        "building_id": "h"}
MI.note_left(ann, ring, w)
assert ann["_left_items"]["r1"]["x"] == 5
# someone moved it to the bedroom
w["placed_items"]["r1"] = dict(ring, x=20, y=20)
import systems.room_assignment as RA
RA.room_at = lambda world, x, y: "h:bedroom_1" if x >= 15 else "h:kitchen_0"
HS._rooms_in_order = lambda c, world, b, first: ["h:kitchen_0", "h:bedroom_1"]
MI.sweep(w)                                                    # notices
case = ann["missing_items"]["r1"]
assert case["stage"] == "search", case
for _ in range(8):                                             # walks the rooms
    w["tick"] += MI.ROOM_LINGER_S + 1
    if case.get("going_to"):
        ann["x"], ann["y"] = (20, 20) if "bedroom" in case["going_to"] else (5, 5)
    MI.sweep(w)
assert case["stage"] == "found" and any(i["id"] == "r1" for i in ann["inventory"]), case

# ── stolen: search fails, a witness names the thief, reported by phone -> 911 call, theft incident, investigation ──
bob = P("bob", traits=["dishonest"])
cat = P("cat")
ann2 = P("ann", inventory=[{"id": "ph", "object_type": "phone", "states": {"battery": 90}}])
w = W(ann2, bob, cat)
ring = {"id": "r2", "template_id": "ring", "name": "Gold Ring", "owner_id": "ann", "location": "placed", "x": 5, "y": 5,
        "building_id": "h"}
MI.note_left(ann2, ring, w)
bob["inventory"].append(dict(ring, location="pocket", stolen_from="ann"))
cat["memories"].append({"text": "I saw Bob Doe take Ann Doe's Gold Ring.", "tags": ["theft", "witness"], "people": ["bob", "ann"]})
HS._rooms_in_order = lambda c, world, b, first: []
MI.sweep(w)
case = ann2["missing_items"]["r2"]
assert case["stage"] == "ask", case["stage"]
random.seed(0)
calls = []
import systems.emergency as EM
EM.create_911_call = lambda world, c, t, rep, incident_id=None: calls.append(rep) or {"id": "call_x"}
for _ in range(4):
    w["tick"] += MI.SWEEP_S
    MI.sweep(w)
assert case["suspect_id"] == "bob" and case["stage"] == "reported" and case["how"] == "phone", case
assert calls and "Bob" in calls[0], calls
inc = w["incidents"][-1]
assert inc["type"] == "theft" and inc["investigation"]["status"] == "open" and inc["offender_id"] == "bob"

# the investigation: solved -> the ring comes back
random.seed(1)
INV.BASE_SOLVE = 1.0
w["tick"] = inc["investigation"]["due"] + 1
INV.sweep(w)
assert inc["investigation"]["status"] == "solved" and any(i["id"] == "r2" for i in ann2["inventory"])
assert case["stage"] == "found"

# closed without result -> an insurance claim on the household's policy
from systems.subscriptions import subscribe_household
hh = w["households"]["hh"]
subscribe_household(w, hh, "insurance_home_meridian", by=ann2, how="online")
inc2 = {"id": "inc_z", "type": "theft", "victim_id": "ann", "item_id": "gone", "item_name": "Watch", "item_value": 300,
        "participants": ["ann"]}
INV.open_investigation(w, inc2)
w["incidents"].append(inc2)
w["tick"] = inc2["investigation"]["due"] + 1
before = hh["wealth"]
INV.sweep(w)
assert inc2["investigation"]["status"] == "closed" and inc2["investigation"]["claim"]["outcome"] == "paid"
assert hh["wealth"] == before + 300, (before, hh["wealth"])

# claim odds come from the company profile: a company that always denies pays nothing
DEFS["company_templates"]["meridian_insurance"]["insurance_terms"]["deny_pct"] = 1.0
rec = IM.claim(w, ann2, 500, "a bike")
assert rec["outcome"] == "denied" and rec["paid"] == 0
DEFS["company_templates"]["meridian_insurance"]["insurance_terms"].update(deny_pct=0.0, half_pct=1.0)
rec = IM.claim(w, ann2, 500, "a bike")
assert rec["outcome"] == "half" and rec["paid"] == 250
assert "Northstar" in IM.describe_offers(w) and "turns down" in IM.describe_offers(w)

# ── decisions on hold: skip, hold for the partner, resume after they've talked ─────────────────────────────────────
pam = P("pam")
dan = P("dan")
pam["relationships"]["dan"] = {"is_partner": True}
w = W(pam, dan)
random.seed(5)
undecided = P("x", household_id="none")
outs = [PD.decide(w, undecided, {"type": "computer_order_item", "template_id": "ring"}) for _ in range(200)]
assert 0.05 < outs.count("skip") / 200 < 0.3 and "hold" not in outs        # nobody to ask: go or skip
PD.SKIP = 0.0
PD.CONSULT = 1.0
assert PD.decide(w, pam, {"type": "subscribe_service", "service_id": "insurance_home_northstar"}) == "hold"
d = PD.pending(pam)[0]
assert d["with"] == "dan" and "Northstar" in d["label"]
routed = []
AR.route_action = lambda c, world, a, s, *x, **k: routed.append(a)
pam["conversation_log"] = [{"participants": ["pam", "dan"], "ended_tick": w["tick"] + 5}]
w["tick"] += 10
PD.sweep(w)
assert d["status"] == "done" and routed[0]["_resumed"] and routed[0]["service_id"] == "insurance_home_northstar"

# ── a sales call: switch when it's better (and they don't hold) ─────────────────────────────────────────────────────
PD.CONSULT = 0.0
w = W(P("ann", inventory=[{"id": "ph", "object_type": "phone", "states": {"battery": 90}}], traits=["frugal"]))
hh = w["households"]["hh"]
subscribe_household(w, hh, "insurance_home_meridian")
offer = [o for o in IM.offers(w) if o["company_id"] == "northstar_insurance"][0]
random.seed(2)
res = IM.sales_call(w, hh, offer, rng=random.Random(2))
assert res in ("switched", "declined"), res
if res == "switched":
    assert list(hh["subscriptions"].values())[0]["service_id"] == "insurance_home_northstar"
    assert w["characters"]["ann"]["purchases"][-1]["how"] == "sales call"

# ── shopping online lists products and services; insurance lists every insurer's offer ─────────────────────────────
c = w["characters"]["ann"]
text, hits = OS.shop(w, c, "laptop")
assert "Basic Laptop" in text and "computer_order_item laptop_basic" in text
text, _ = OS.shop(w, c, "insurance")
assert "Meridian HomeGuard" in text and "Northstar Home Shield" in text and "subscribe_service" in text

# ── purchases and emergencies views ─────────────────────────────────────────────────────────────────────────────────
PU.log(w, c, "product", "laptop_basic", "Basic Laptop", price=600, how="online", status="ordered", delivery_id="dlv_1")
w["deliveries"] = [{"id": "dlv_1", "status": "in_transit", "arrival_tick": w["tick"] + 7200}]
v = PU.view(c, w)
assert v["purchases"][0]["status"] == "on its way" and v["purchases"][0]["arrives_in_s"] == 7200 and v["subscriptions"]
w["calls"] = [{"id": "call_1", "caller": "ann", "type": "police", "report": "My ring was stolen.", "status": "dispatched", "tick": 5}]
c["missing_items"] = {"r9": {"item_id": "r9", "name": "Ring", "stage": "reported", "since": 3, "incident_id": None}}
e = EV.view(c, w)
assert e["calls"][0]["said"] == "My ring was stolen." and e["cases"][0]["open"] and e["cases"][0]["title"] == "Missing: Ring"
print("all passed")
