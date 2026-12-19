"""
systems/venues.py -- places on the town map: businesses you walk into, empty lots, and sellers roaming the park.

The town map (100x100, roads every 20 tiles) had houses along the top and nothing else: every errand, doctor's visit or
shop meant going off-grid. These are the on-grid alternative.

  venue templates   definitions.json "venue_templates": kind building | lot | mobile; name, model (a placeholder block
                    until a mesh is set), footprint, opening hours, average visit, services (name, price, duration,
                    effect) and products (item template, price), staff roles, rent for a lot, roaming zone for a seller.
  instances         world["venues"][id]: where it stands (footprint, entrance), its staff (names), takings, and for a
                    lot its tenant; for a seller where it is now. Seeded once (LAYOUT, SELLERS) by ensure_venues() on
                    every load -- idempotent.
  on the map        each venue is a world_objects entry (type venue / lot / mobile_vendor) -- the client draws a block
                    (main.js::updateWorldObjects). A building's footprint is solid for outdoor navigation; its
                    entrance is the sidewalk tile in front of it.
  outdoor zones     world["outdoor_zones"]: the map split into named areas, like rooms outside (zone_at()).
  visiting          ACTION visit_place | the place | what for: walk to the entrance; there, if it's open (and they're
                    old enough, and can pay), the character disappears inside (travel_state "inside_venue",
                    travel_hidden -- the agent loop and the client treat it like a trip) for the service's duration,
                    else the average visit; what they bought goes in their pocket, a service has its effect, and they
                    come out at the entrance. A seller is walked up to; buying from them is on the spot, a private
                    service hides both for its duration.
  sellers           roam their zone during their hours; one passing close by asks if they need anything (a line over
                    their head, and the offer in the character's mind for their next turn).
  lots              for rent; now and then a business moves in (a company template from the lot's lease_candidates)
                    and later moves out again.
"""

import random

from core import scheduler as _scheduler

OWNER = "venues"
SWEEP_S = 2
TRIP_TTL_S = 30 * 60               # a walk to a place that hasn't arrived by then is given up
ARRIVE_TILES = 1.6
APPROACH_COOLDOWN_S = 2 * 3600
OFFER_KEEP_S = 15 * 60
SAYS_S = 8
SELLER_STEP_EVERY_S = SWEEP_S     # one tile a sweep
LABEL_EVERY_S = 60
SELLER_NEW_WAYPOINT_S = 90
SELLER_SEEN_TILES = 12             # a seller is among the places a character knows of only this close (or when offered)
LEASE_AT_S = 6 * 3600               # once a day, at six in the morning

# The map: blocks between the roads (every 20 tiles; sidewalks at +1/+19). Houses stand along the top (y < 20).
ZONES = [
    {"id": "residential_row", "name": "Residential Row", "x1": 0, "y1": 0, "x2": 99, "y2": 19},
    {"id": "civic_block", "name": "the Civic Block", "x1": 20, "y1": 20, "x2": 39, "y2": 39},
    {"id": "main_street", "name": "Main Street", "x1": 40, "y1": 20, "x2": 59, "y2": 39},
    {"id": "market_row", "name": "Market Row", "x1": 60, "y1": 20, "x2": 79, "y2": 39},
    {"id": "central_park", "name": "Central Park", "x1": 40, "y1": 40, "x2": 59, "y2": 59, "park": [42, 42, 58, 58]},
]
OUTSKIRTS = {"id": "outskirts", "name": "the outskirts"}

# (id, template, x0, y0, name) -- footprint from the template; the entrance is the sidewalk tile north of its middle.
LAYOUT = [
    ("hospital_1", "hospital", 22, 22, "St. Mary's Hospital"),
    ("police_1", "police_station", 33, 22, "Town Police Station"),
    ("post_office_1", "post_office", 42, 22, "Post Office"),
    ("corner_store_1", "convenience_store", 49, 22, "Corner Store"),
    ("liquor_1", "liquor_store", 55, 22, "Bottle Shop"),
    ("lot_1", "empty_lot", 62, 22, "Lot 1, Market Row"),
    ("lot_2", "empty_lot", 68, 22, "Lot 2, Market Row"),
    ("lot_3", "empty_lot", 74, 22, "Lot 3, Market Row"),
]
SELLERS = [
    ("dealer_1", "drug_dealer", "Rico"),
    ("worker_1", "street_worker", "Candy"),
    ("worker_2", "street_worker", "Jade"),
]

OBJ_TYPE = {"building": "venue", "lot": "lot", "mobile": "mobile_vendor"}

# The park is a place too: visit_place | Central Park | a walk / a jog / sit in the grass.
PARK_ID = "central_park"
PARK_MINUTES = 30
PARK_MODES = (("jog", ("jog", "run", "exercise")), ("sit", ("sit", "relax", "grass", "picnic", "read", "rest")))


# ── templates and instances ──────────────────────────────────────────────────────────────────────────────────────────

def templates(world):
    t = (world.get("definitions") or {}).get("venue_templates")
    if t is None:
        try:
            from core.definitions import load_definitions
            t = load_definitions(world.get("sim_id", "default")).get("venue_templates")
        except Exception:                                 # noqa: BLE001
            t = None
    return {k: v for k, v in (t or {}).items() if not k.startswith("_") and isinstance(v, dict)}


def venues(world):
    return world.setdefault("venues", {})


def spec(world, v):
    """The template a venue runs on -- for a leased lot, the business that moved in."""
    base = templates(world).get(v.get("template")) or {}
    tenant = v.get("tenant")
    if v.get("kind") == "lot" and tenant:
        return {**base, **tenant, "kind": "building"}
    return base


def get(world, venue_id):
    return venues(world).get(venue_id)


def _ticks(minutes):
    from core.tick_schedule import TICK_RATE_SECONDS
    return max(1, round(minutes * 60 / TICK_RATE_SECONDS))


def _hour(world):
    return (world.get("calendar") or {}).get("hour", 12)


def hours_open(hours, world):
    if not hours:
        return True
    o, cl = hours.get("open", 0), hours.get("close", 24)
    h = _hour(world)
    return (o <= h < cl) if o <= cl else (h >= o or h < cl)


def is_open(world, v):
    s = spec(world, v)
    if v.get("kind") == "lot" and not v.get("tenant"):
        return False
    if v.get("kind") == "mobile":
        return bool(v.get("present")) and not _busy(world, v)
    return hours_open(s.get("opening_hours"), world)


def _busy(world, v):
    return (v.get("busy_until") or 0) > world.get("tick", 0)


def _hours_text(hours):
    if not hours:
        return "always open"
    o, cl = hours.get("open", 0), hours.get("close", 24)
    if o == 0 and cl >= 24:
        return "open 24h"
    return f"{o:02d}:00-{cl % 24:02d}:00"


def _staff(world, n, seed):
    reg = (world.get("definitions") or {}).get("name_registry") or {}
    firsts = (reg.get("male_first") or ["Sam", "Alex", "Jordan"]) + (reg.get("female_first") or ["Maria", "Lee", "Kim"])
    lasts = reg.get("family_names") or ["Smith", "Jones", "Brown"]
    rng = random.Random(seed)
    return [f"{rng.choice(firsts)} {rng.choice(lasts)}" for _ in range(max(0, int(n or 0)))]


def zone_at(world, x, y):
    for z in world.get("outdoor_zones") or ZONES:
        if z["x1"] <= x <= z["x2"] and z["y1"] <= y <= z["y2"]:
            return z
    return OUTSKIRTS


def footprint(v):
    return [(x, y) for x in range(v["x0"], v["x0"] + v["w"]) for y in range(v["y0"], v["y0"] + v["h"])]


# ── seeding and the map ───────────────────────────────────────────────────────────────────────────────────────────────

def ensure_venues(world, sim_id="default"):
    """Seed the town's places once, keep their map objects, and make the map reflect them (park ground, solid
    footprints). Safe to call on every load."""
    tpl = templates(world)
    if not tpl:
        return
    world["outdoor_zones"] = [dict(z) for z in ZONES]
    vs = venues(world)
    for vid, tid, x0, y0, name in LAYOUT:
        t = tpl.get(tid)
        if not t or vid in vs:
            continue
        fp = t.get("footprint") or {"w": 4, "h": 4}
        w, h = int(fp.get("w", 4)), int(fp.get("h", 4))
        vs[vid] = {"id": vid, "template": tid, "kind": t.get("kind", "building"), "name": name,
                   "x0": x0, "y0": y0, "w": w, "h": h,
                   "entrance": {"x": x0 + w // 2, "y": y0 - 1},
                   "zone": zone_at(world, x0, y0)["id"],
                   "staff": _staff(world, t.get("staff_count"), vid), "takings": 0.0,
                   "tenant": None, "available_for_rent": t.get("kind") == "lot",
                   "rent_per_week": t.get("rent_per_week")}
    for vid, tid, name in SELLERS:
        t = tpl.get(tid)
        if not t or vid in vs:
            continue
        z = next((z for z in ZONES if z["id"] == t.get("roam_zone")), ZONES[-1])
        rng = random.Random(vid)
        x, y = rng.randint(z["x1"] + 3, z["x2"] - 3), rng.randint(z["y1"] + 3, z["y2"] - 3)
        vs[vid] = {"id": vid, "template": tid, "kind": "mobile", "name": name, "x": x, "y": y, "w": 1, "h": 1,
                   "zone": z["id"], "present": False, "busy_until": 0, "takings": 0.0, "waypoint": None}
    for v in vs.values():
        sync_object(world, v, mark=False)
    apply_map(world, sim_id)


def apply_map(world, sim_id="default"):
    """Park ground, and building footprints solid, on the outdoor tiles; outdoor navigation rebuilt to match; gateway
    replicas told the map changed (core/replication.py)."""
    lookup = world.get("world_tile_lookup")
    if not lookup:
        return False
    changed = False
    for z in world.get("outdoor_zones") or ZONES:
        if z.get("park"):
            x1, y1, x2, y2 = z["park"]
            for x in range(x1, x2 + 1):
                for y in range(y1, y2 + 1):
                    t = lookup.get(f"{x},{y}")
                    if t and t.get("type") != "park":
                        t.update(type="park", district="park", movement_cost=1.2, noise=0.02, safety=0.9)
                        changed = True
    for v in venues(world).values():
        if v.get("kind") == "mobile":
            continue
        solid = v.get("kind") != "lot" or bool(v.get("tenant"))
        for x, y in footprint(v):
            t = lookup.get(f"{x},{y}")
            if t and t.get("walkable", True) == solid:
                t["walkable"] = not solid
                t["venue_id"] = v["id"]
                changed = True
    if changed:
        from systems.outdoor_navigation import build_outdoor_navigation
        build_outdoor_navigation(world)
        import sys
        db = sys.modules.get("db")                        # loaded wherever there is a live world (not in unit tests)
        if db is not None:
            try:
                cached = db._static_world_cache.get(sim_id)
                if cached is not None:
                    cached["outdoor_navigation"] = world["outdoor_navigation"]
                db._note_static_changed()
            except Exception as exc:                      # noqa: BLE001
                print(f"[venues] map refresh: {exc!r}")
    return changed


def _obj_id(v):
    return f"venue:{v['id']}"


def sync_object(world, v, mark=True):
    """The venue's world_objects entry (what the client draws), updated in place."""
    s = spec(world, v)
    model = s.get("model") or {}
    kind = v.get("kind")
    if kind == "mobile":
        cx, cy = v.get("x", 0), v.get("y", 0)
    else:
        cx, cy = v["x0"] + (v["w"] - 1) / 2, v["y0"] + (v["h"] - 1) / 2
    open_now = is_open(world, v)
    if kind == "lot" and not v.get("tenant"):
        label = f"{v['name']} -- FOR RENT (${v.get('rent_per_week') or 0}/week)"
    elif kind == "lot":
        label = f"{v['tenant'].get('name')} ({'open' if open_now else 'closed'})"
    elif kind == "mobile":
        label = v["name"]
    else:
        label = f"{v['name']} ({'open' if open_now else 'closed'})"
    says = v.get("says") if (v.get("says_until") or 0) > world.get("tick", 0) else None
    obj = {"id": _obj_id(v), "type": OBJ_TYPE.get(kind, "venue"), "venue_id": v["id"], "template": v["template"],
           "x": cx, "y": cy, "w": v.get("w", 1), "h": v.get("h", 1),
           "height": model.get("height", 3), "color": model.get("color", "#999999"), "model": model.get("mesh"),
           "name": v["name"], "label": label, "open": open_now,
           "present": (bool(v.get("present")) and not _busy(world, v)) if kind == "mobile" else True,
           "entrance": v.get("entrance"), "says": says}
    lst = world.setdefault("world_objects", [])
    if not isinstance(lst, list):
        return obj
    for i, o in enumerate(lst):
        if isinstance(o, dict) and o.get("id") == obj["id"]:
            if o == obj:
                return o
            lst[i] = obj
            break
    else:
        lst.append(obj)
    if mark:
        _dirty(world, obj["id"])
    return obj


def _mark(world, key, ids):
    """sim_loop.py::_mark_dirty, without importing sim_loop (and with it the database) from here."""
    dirty = world.setdefault("_dirty", {"chars": [], "props": [], "placed_items": [], "world_objects": []})
    dirty.setdefault(key, []).extend(ids)


def _dirty(world, obj_id):
    _mark(world, "world_objects", [obj_id])


# ── what a character knows of ─────────────────────────────────────────────────────────────────────────────────────────

def _age(c):
    return c.get("age") if isinstance(c.get("age"), (int, float)) else 30


def allowed(c, s, item=None):
    """Old enough for the place (and for this product or service)."""
    need = max(s.get("min_age") or 0, (item or {}).get("min_age") or 0)
    return _age(c) >= need


def offerings(world, v, c=None):
    """[(kind, entry, label, price)] of what the venue offers (to c: what they're old enough for)."""
    s = spec(world, v)
    out = []
    for sv in s.get("services") or []:
        if c is None or allowed(c, s, sv):
            out.append(("service", sv, sv.get("name") or sv.get("id"), float(sv.get("price") or 0)))
    item_tpl = (world.get("definitions") or {}).get("item_templates") or {}
    for p in s.get("products") or []:
        if c is None or allowed(c, s, p):
            name = p.get("name") or (item_tpl.get(p.get("item_template")) or {}).get("name") \
                or str(p.get("item_template", "something")).replace("_", " ")
            out.append(("product", p, name, float(p.get("price") or 0)))
    return out


def _dist(c, x, y):
    return abs((c.get("x") or 0) - x) + abs((c.get("y") or 0) - y)


def _where(v):
    return (v["x"], v["y"]) if v.get("kind") == "mobile" else (v["entrance"]["x"], v["entrance"]["y"])


def places_for(c, world):
    """Every place c could walk to, for their context: [{id, name, summary}] -- the ones that matter to them right now
    first (relevance()), each with why when there's a reason; a seller only when close by or just offered, and nothing
    a minor shouldn't be offered."""
    offer = c.get("_vendor_offer") or {}
    fresh = world.get("tick", 0) - (offer.get("tick") or -10 ** 9) < _ticks(OFFER_KEEP_S / 60)
    sig = _signals(c, world)
    out = []
    for v in venues(world).values():
        s = spec(world, v)
        if not allowed(c, s):
            continue
        if v.get("kind") == "lot" and not v.get("tenant"):
            continue
        x, y = _where(v)
        d = _dist(c, x, y)
        if v.get("kind") == "mobile":
            if not v.get("present") or (d > SELLER_SEEN_TILES and not (fresh and offer.get("venue") == v["id"])):
                continue
        items = offerings(world, v, c)
        what = ", ".join(f"{lbl} ${price:g}" if price else lbl for _, _, lbl, price in items[:5])
        if len(items) > 5:
            what += f", and {len(items) - 5} more"
        open_now = is_open(world, v)
        state = "open" if open_now else "closed"
        if v.get("kind") == "mobile":
            who = s.get("name", "someone").lower()
            summary = f"{v['name']}, a {who} {'nearby' if d <= 4 else 'in ' + zone_at(world, x, y)['name']}"
        else:
            summary = f"{v['name']} ({state}, {_hours_text(s.get('opening_hours'))})"
        if what:
            summary += f": {what}"
        score, why = relevance(c, world, sig, items, s, open_now, d)
        if why:
            summary += f" -- {why}"
        out.append({"id": v["id"], "name": v["name"], "kind": s.get("name"), "summary": summary, "_r": score})
    park = next((z for z in world.get("outdoor_zones") or ZONES if z["id"] == PARK_ID), None)
    if park and park.get("park"):
        x1, y1, x2, y2 = park["park"]
        d = _dist(c, (x1 + x2) // 2, (y1 + y2) // 2)
        score, why = relevance(c, world, sig, [("park", {}, "a walk", 0.0)], {"_park": True}, True, d)
        summary = "Central Park (always open): a walk, a jog, or sitting in the grass -- time outdoors"
        if why:
            summary += f" -- {why}"
        out.append({"id": PARK_ID, "name": park["name"].replace("the ", ""), "kind": "park", "summary": summary,
                    "_r": score})
    out.sort(key=lambda e: -e.pop("_r"))
    return out


# ── what makes a place matter to someone right now ──────────────────────────────────────────────────────────────────

# Words in an intention (its type and reason) that point at a kind of place.
_INTENT_WORDS = (
    ("food", ("eat", "hungry", "food", "meal", "snack", "groceries", "grocery", "lunch", "dinner", "breakfast")),
    ("drink", ("drink", "thirst", "dehydrat")),
    ("medical", ("doctor", "medical", "injur", "sick", "hospital", "checkup", "pain", "wound", "prescription", "medicine")),
    ("police", ("police", "report", "crime", "complain", "fine", "assault", "stolen", "theft")),
    ("mail", ("mail", "letter", "package", "parcel", "post", "stamp")),
    ("outdoors", ("walk", "jog", "run", "exercise", "outdoors", "outside", "nature", "fresh air", "park")),
)
_PARK_NEEDS = {"nature": 1.0, "exercise": 0.8, "solitude": 0.5}


def _signals(c, world):
    """What c wants right now, as {signal: (weight 0-1, why)}."""
    sig = {}

    def add(k, w, why):
        if w > sig.get(k, (0, ""))[0]:
            sig[k] = (min(1.0, w), why)

    body = c.get("body") or {}
    hunger, hydration = body.get("hunger"), body.get("hydration")
    if isinstance(hunger, (int, float)) and hunger >= 50:
        add("food", (hunger - 40) / 60, "you're hungry")
    if isinstance(hydration, (int, float)) and hydration <= 40:
        add("drink", (50 - hydration) / 50, "you're thirsty")
    if isinstance(body.get("sickness"), (int, float)) and body["sickness"] >= 30:
        add("medical", body["sickness"] / 100, "you're feeling sick")
    parts = ((c.get("health_state") or {}).get("body_parts") or {}).values()
    hurt = [p for p in parts if isinstance(p, dict) and p.get("severity_level") in ("medium", "high", "severe", "critical")]
    if hurt or (c.get("health_state") or {}).get("active_emergencies"):
        add("medical", 0.9, "you're hurt")
    for typ, a in (c.get("addictions") or {}).items():
        sev = (a or {}).get("severity") or 0
        if typ != "food" and sev > 0:
            add("addiction:" + typ, 0.3 + 0.7 * min(1.0, sev), f"you crave {typ.replace('_', ' ')}")
    for nid, w in _PARK_NEEDS.items():
        f = ((c.get("lt_needs") or {}).get(nid) or {}).get("frustration") or 0
        if f > 0.3:
            add("outdoors", f * w, {"nature": "you've been missing time outdoors", "exercise": "you haven't exercised in a while",
                                    "solitude": "you could use time to yourself"}[nid])
    intents = list(c.get("active_intentions") or [])
    if isinstance(c.get("current_intention"), dict):
        intents.append(c["current_intention"])
    words = []
    for it in intents:
        if not isinstance(it, dict):
            continue
        text = f"{it.get('type', '')} {it.get('reason', '')} {it.get('goal', '')} {it.get('description', '')}".lower()
        text = text.replace("_", " ").replace(":", " ")
        words.append(text)
        pri = min(1.0, (it.get("priority") or 50) / 100)
        for k, keys in _INTENT_WORDS:
            if any(w in text for w in keys):
                add(k, 0.5 + 0.5 * pri, "something you mean to do")
    sig["_intent_text"] = (0, " ".join(words))
    return sig


def relevance(c, world, sig, items, s, open_now, d):
    """(score, why) of a place for c now: what it offers against what they want, whether it's open, whether they can
    pay, and how far it is (a tie-breaker)."""
    item_tpl = (world.get("definitions") or {}).get("item_templates") or {}
    offers = {}                                             # signal -> True
    if s.get("_park"):
        offers["outdoors"] = True
    for kind, entry, label, price in items:
        if kind == "product":
            t = item_tpl.get(entry.get("item_template")) or {}
            cat = t.get("category")
            if cat == "food":
                offers["food"] = True
            if cat == "drink" and not t.get("addiction_type") == "alcohol":
                offers["drink"] = True
            if t.get("addiction_type"):
                offers["addiction:" + t["addiction_type"]] = True
            if cat == "drug" and not t.get("addiction_type"):
                for a in ("cannabis", "weed"):
                    offers["addiction:" + a] = True
        eff = str(entry.get("effect") or "")
        if eff.startswith("medical") or eff == "prescription":
            offers["medical"] = True
        if eff in ("report_crime", "complaint", "pay_fine"):
            offers["police"] = True
        if eff == "mail":
            offers["mail"] = True
    score, why = 0.0, ""
    for k in offers:
        w, reason = sig.get(k, (0, ""))
        if w > score:
            score, why = w, reason
    text = sig.get("_intent_text", (0, ""))[1]
    if text:                                                # an intention that names what the place offers
        for _, entry, label, _ in items:
            lbl = str(label).lower()
            if len(lbl) > 3 and lbl in text and 0.8 > score:
                score, why = 0.8, f"you mean to get {label.lower()}"
    if not open_now:
        score *= 0.3
        why = f"{why} (but it's closed)" if why else ""
    money = c.get("money")
    prices = [p for *_, p in items if p]
    if why and prices and isinstance(money, (int, float)) and money < min(prices):
        score *= 0.3
        why += " (but you can't afford it)"
    return score - min(d, 200) / 2000.0, why


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


# ── visiting ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _choose(world, v, c, what):
    """The offering `what` names (fuzzy), or None."""
    items = offerings(world, v, None)
    if not items:
        return None
    w = " ".join(str(what or "").lower().replace("_", " ").split())
    if not w:
        return None
    best, best_score = None, 0.0
    import difflib
    for it in items:
        kind, entry, label, price = it
        keys = {str(label).lower(), str(entry.get("id") or "").replace("_", " "),
                str(entry.get("item_template") or "").replace("_", " ")}
        for k in keys:
            if not k:
                continue
            score = 1.0 if (k in w or w in k) else difflib.SequenceMatcher(None, w, k).ratio()
            if score > best_score:
                best, best_score = it, score
    return best if best_score >= 0.55 else None


def route_visit(c, world, action):
    """ACTION visit_place: walk to the place (its entrance, or the seller where they are now)."""
    vid = action.get("target")
    if vid and vid not in venues(world) and vid != PARK_ID and ":" in str(vid):
        # a room or a house, not a place in town -- live, sims used visit_place to walk to the dining room
        from systems.action_router import _route_move
        _route_move(c, world, {**action, "type": "move"})
        return True
    if vid == PARK_ID:
        return _to_park(c, world, action.get("what") or action.get("detail") or "")
    v = get(world, vid)
    if not v:
        _tell(c, "You don't know a place by that name around town.")
        return False
    if c.get("inside_venue"):
        _tell(c, "You're already inside somewhere.")
        return False
    what = action.get("what") or action.get("detail") or ""
    c["_venue_trip"] = {"venue": vid, "what": what, "tick": world.get("tick", 0), "tries": 0}
    x, y = _where(v)
    if _dist(c, x, y) <= ARRIVE_TILES:
        arrive(c, world)
        return True
    return _walk(c, world, v, x, y)


# ── the park ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _park_tile(world, rng=None):
    rng = rng or random.Random()
    z = next((z for z in world.get("outdoor_zones") or ZONES if z["id"] == PARK_ID), None)
    if not z or not z.get("park"):
        return None
    x1, y1, x2, y2 = z["park"]
    for _ in range(30):
        x, y = rng.randint(x1, x2), rng.randint(y1, y2)
        if _walkable(world, x, y):
            return x, y
    return None


def _park_mode(what):
    w = str(what or "").lower()
    for mode, words in PARK_MODES:
        if any(k in w for k in words):
            return mode
    return "walk"


def _to_park(c, world, what):
    spot = _park_tile(world)
    if not spot:
        _tell(c, "There's no park to go to.")
        return False
    c["_venue_trip"] = {"venue": PARK_ID, "what": what, "tick": world.get("tick", 0), "tries": 0, "spot": list(spot)}
    if zone_at(world, c.get("x") or -1, c.get("y") or -1)["id"] == PARK_ID and not c.get("building_id"):
        _in_park(c, world, c.pop("_venue_trip"))
        return True
    return _walk(c, world, {"id": PARK_ID, "name": "Central Park"}, *spot)


def _in_park(c, world, trip):
    """In the park: a walk around it (from one spot to the next), a jog, or sitting in the grass."""
    c["move_target"] = None
    mode = _park_mode(trip.get("what"))
    tick = world.get("tick", 0)
    if mode == "jog":
        from systems.action_router import _route_exercise_activity
        _route_exercise_activity(c, world, {"type": "jog"}, "jog")
    elif mode == "sit":
        from systems.action_router import _scaffold, _occupy
        from systems.posture import set_posture
        set_posture(c, world, "sitting_floor")
        c["activity"] = _occupy(c, world, _scaffold(c, world, "relax_outdoors", interaction="relax",
                                                     duration=_ticks(PARK_MINUTES)))
    else:
        c["_park_walk"] = {"until": tick + _ticks(PARK_MINUTES), "started": tick}
        _park_step(c, world)
    _tell(c, {"jog": "You're jogging in Central Park.", "sit": "You sit down in the grass in Central Park.",
              "walk": "You're taking a walk around Central Park."}[mode])
    return True


def _park_step(c, world):
    spot = _park_tile(world)
    if spot:
        _walk(c, world, {"id": PARK_ID, "name": "Central Park"}, *spot)
        c.pop("_venue_trip", None)                        # _walk is reused for the strides, not as a trip
        if c.get("move_target"):
            c["move_target"]["target_type"] = "park_walk"


def _park_walk_tick(c, world):
    pw = c["_park_walk"]
    mt = c.get("move_target") or {}
    if c.get("is_moving") and mt.get("target_type") != "park_walk":
        c.pop("_park_walk", None)                         # they've gone off to do something else
        return
    if c.get("is_moving") or c.get("route"):
        return
    if world.get("tick", 0) >= pw["until"]:
        c.pop("_park_walk", None)
        c["move_target"] = None
        try:
            from systems.lt_needs import satisfy_lt_need
            satisfy_lt_need(c, "nature", world)
            from brain.actionplans.resolvers import nobody_in_view
            if nobody_in_view(c, world):
                satisfy_lt_need(c, "solitude", world)
        except Exception:                                 # noqa: BLE001
            pass
        try:
            from brain.memory import store_memory
            store_memory(c, "I took a walk around Central Park.", importance=0.25, tags=["park", "outdoors"],
                         tick=world.get("tick", 0), source="internal")
        except Exception:                                 # noqa: BLE001
            pass
        _tell(c, "You've had your walk in the park.")
        return
    _park_step(c, world)


def _walk(c, world, v, x, y):
    from systems.navigation import plan_character_route
    c["move_target"] = {"x": x, "y": y, "target_id": v["id"], "target_type": "venue"}
    if plan_character_route(world, c, x, y):
        c["animation_state"] = "walk"
        from systems.movement import start_moving
        start_moving(c, world)
        return True
    c.pop("_venue_trip", None)
    c["move_target"] = None
    _tell(c, f"You can't find a way to {v['name']} from here.")
    return False


def arrive(c, world):
    """At the entrance (or the seller): go in and do what they came for -- or find out why not."""
    trip = c.pop("_venue_trip", None) or {}
    if trip.get("venue") == PARK_ID:
        return _in_park(c, world, trip)
    v = get(world, trip.get("venue"))
    if not v:
        return False
    c["move_target"] = None
    s = spec(world, v)
    if not allowed(c, s):
        _tell(c, f"{v['name']} won't serve you -- you're too young.")
        return False
    if not is_open(world, v):
        if v.get("kind") == "mobile":
            _tell(c, f"{v['name']} isn't around right now.")
        else:
            _tell(c, f"{v['name']} is closed ({_hours_text(s.get('opening_hours'))}).")
        return False
    choice = _choose(world, v, c, trip.get("what"))
    if choice and not allowed(c, s, choice[1]):
        _tell(c, f"They won't sell you {choice[2]} -- you're too young.")
        return False
    price = choice[3] if choice else 0.0
    treat = c.get("_treat_paid") or {}
    if treat.get("venue") == v["id"]:                   # paid for already (systems/trades.py: someone's treat)
        c.pop("_treat_paid", None)
        price = 0.0
    if price:
        from systems.personal_items import pay_from_wallet
        if not pay_from_wallet(c, world, price):
            _tell(c, f"You can't afford {choice[2]} at {v['name']} (${price:g}).")
            return False
        v["takings"] = round((v.get("takings") or 0) + price, 2)
    if v.get("kind") == "mobile" and not (choice and choice[0] == "service" and choice[1].get("private")):
        _done(c, world, v, choice, price)             # bought on the spot
        return True
    if choice is None and v.get("kind") == "mobile":
        items = offerings(world, v, c)
        _tell(c, f"{v['name']} has: " + ", ".join(f"{lbl} (${p:g})" for _, _, lbl, p in items) + ". Say what you want.")
        return False
    minutes = (choice[1].get("duration_minutes") if choice else None) or s.get("avg_visit_minutes") or 15
    enter(c, world, v, choice, price, minutes)
    return True


def enter(c, world, v, choice, price, minutes):
    """Inside (out of sight) for `minutes`."""
    tick = world.get("tick", 0)
    until = tick + _ticks(minutes)
    if c.get("activity"):
        try:
            from systems.occupancy import interrupt_activity
            interrupt_activity(c, world, reason=f"they went into {v['name']}")
        except Exception:                                 # noqa: BLE001
            c["activity"] = None
    c["inside_venue"] = {"id": v["id"], "until": until, "entered": tick, "price": price,
                         "choice": {"kind": choice[0], "entry": choice[1], "label": choice[2]} if choice else None}
    c["travel_state"] = "inside_venue"
    c["travel_hidden"] = True
    c["is_moving"] = False
    c["route"] = []
    if v.get("kind") == "mobile":                       # a private service: the seller goes with them
        v["busy_until"] = until
        sync_object(world, v)
    _mark_char(world, c)


def _mark_char(world, c):
    _mark(world, "chars", [c["id"]])


def leave(c, world):
    """Out again at the entrance, with what they came for."""
    inside = c.pop("inside_venue", None) or {}
    if c.get("travel_state") == "inside_venue":
        c["travel_state"] = None
    c["travel_hidden"] = False
    v = get(world, inside.get("id"))
    if v and v.get("kind") != "mobile":
        c["x"], c["y"] = v["entrance"]["x"], v["entrance"]["y"]
    ch = inside.get("choice")
    choice = (ch["kind"], ch["entry"], ch["label"], inside.get("price") or 0) if ch else None
    if v:
        _done(c, world, v, choice, inside.get("price") or 0)
        if v.get("kind") == "mobile":
            v["busy_until"] = 0
            sync_object(world, v)
    _mark_char(world, c)


def _done(c, world, v, choice, price):
    """What the visit gave them: the product in their pocket, the service's effect; and a memory of it."""
    s = spec(world, v)
    got = None
    if choice and choice[0] == "product":
        got = _give(c, world, choice[1].get("item_template"))
        if v.get("template") == "drug_dealer":
            from systems.drug_contacts import on_bought_from_seller
            on_bought_from_seller(c, world, v)
        if choice[1].get("item_template") == "condoms":
            c.pop("_needs_condoms", None)
            for it in reversed(c.get("inventory") or []):
                if it.get("template_id") == "condoms":
                    it.update(uses=it.get("uses") or 12, location="pocket")
                    break
    if any(p.get("item_template") == "condoms" for p in s.get("products") or []):
        from systems.condoms import restock as _condoms_restock
        extra = _condoms_restock(c, world)                # out of them: a pack with whatever they came for
        if extra:
            got = f"{got} {extra}" if got else extra
    elif choice and choice[0] == "service":
        got = apply_effect(c, world, v, choice[1])
    what = choice[2] if choice else "a look around"
    paid = f" (${price:g})" if price else ""
    text = f"I went to {v['name']}: {what}{paid}." if v.get("kind") != "mobile" else \
        f"I got {what} from {v['name']}, the {str(s.get('name', 'seller')).lower()}{paid}."
    try:
        from brain.memory import store_memory
        store_memory(c, text, importance=0.35, tags=["venue", v.get("template") or "place"],
                     tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass
    _tell(c, text[0].upper() + text[1:] if not got else f"{text} {got}")
    log = v.setdefault("visits", [])
    log.append({"tick": world.get("tick", 0), "by": c.get("id"), "what": what, "price": price})
    del log[:-20]


def _give(c, world, template_id):
    from systems.personal_items import make_item, add_item
    try:
        item = make_item(template_id, world=world, owner_id=c.get("id"))
    except Exception:                                     # noqa: BLE001
        item = {"id": f"item_{template_id}_{random.randrange(16 ** 6):06x}", "template_id": template_id,
                "name": str(template_id).replace("_", " "), "quantity": 1, "location": "pocket", "states": {},
                "owner_id": c.get("id")}
    add_item(c, item)
    return f"You have the {item.get('name') or str(template_id).replace('_', ' ')} with you."


def apply_effect(c, world, v, service):
    """A service's effect on the character. Returns a short line for them, or None."""
    eff = service.get("effect")
    hs = c.setdefault("health_state", {})
    if eff in ("medical_full", "medical"):
        try:
            from systems.stis import diagnosed
            diagnosed(world, c)
        except Exception as exc:                          # noqa: BLE001
            print(f"[venues] sti: {exc!r}")
    if eff == "medical_full":
        hs["doctor_visits_needed"] = 0
        c["stress"] = max(0, (c.get("stress") or 0) - 15)
        return "You've been seen to properly."
    if eff == "medical":
        hs["doctor_visits_needed"] = max(0, (hs.get("doctor_visits_needed") or 0) - 1)
        c["stress"] = max(0, (c.get("stress") or 0) - 5)
        return "The doctor had a look at you."
    if eff == "prescription":
        return _give(c, world, service.get("gives") or "pain_medication")
    if eff == "report_crime":
        _emit("CrimeReported", {"character_id": c.get("id"), "venue_id": v["id"]})
        return "The officer took your statement."
    if eff == "complaint":
        _emit("ComplaintFiled", {"character_id": c.get("id"), "venue_id": v["id"]})
        return "Your complaint is on file."
    if eff == "pay_fine":
        legal = c.setdefault("legal", {})
        for k in ("outstanding_fines", "fines_owed", "fine_due"):
            if isinstance(legal.get(k), (int, float)) and legal[k] > 0:
                legal[k] = max(0, legal[k] - float(service.get("price") or 0))
        return "The fine is paid."
    if eff == "mail":
        return None
    if eff == "adult_service":
        c["stress"] = max(0, (c.get("stress") or 0) - 15)
        return None
    return None


def _emit(name, payload):
    try:
        from core.event_bus import emit
        emit(name, payload)
    except Exception:                                     # noqa: BLE001
        pass


# ── the sweep ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _check_trip(c, world):
    trip = c.get("_venue_trip")
    if not trip:
        return
    tick = world.get("tick", 0)
    if tick - (trip.get("tick") or 0) > _ticks(TRIP_TTL_S / 60):
        c.pop("_venue_trip", None)
        return
    if c.get("is_moving") or c.get("route"):
        return
    if trip.get("venue") == PARK_ID:
        sx, sy = trip.get("spot") or (0, 0)
        if zone_at(world, c.get("x") or -1, c.get("y") or -1)["id"] == PARK_ID or _dist(c, sx, sy) <= ARRIVE_TILES:
            arrive(c, world)
        elif trip.get("tries", 0) < 3:
            trip["tries"] = trip.get("tries", 0) + 1
            _walk(c, world, {"id": PARK_ID, "name": "Central Park"}, sx, sy)
        else:
            c.pop("_venue_trip", None)
        return
    v = get(world, trip.get("venue"))
    if not v:
        c.pop("_venue_trip", None)
        return
    x, y = _where(v)
    if _dist(c, x, y) <= ARRIVE_TILES:
        arrive(c, world)
    elif trip.get("tries", 0) < 3:                        # a seller moves; a walk can stall
        trip["tries"] = trip.get("tries", 0) + 1
        _walk(c, world, v, x, y)
    else:
        c.pop("_venue_trip", None)
        _tell(c, f"You didn't make it to {v['name']}.")


def _seller_tick(world, v):
    s = spec(world, v)
    tick = world.get("tick", 0)
    present = hours_open(s.get("opening_hours"), world)
    changed = present != v.get("present")
    v["present"] = present
    if present and not _busy(world, v):
        changed |= _roam(world, v)
    if v.get("says") and (v.get("says_until") or 0) <= tick:
        v["says"] = None
        changed = True
    if present and not _busy(world, v):
        changed |= _approach(world, v, s)
    if changed:
        sync_object(world, v)


def _walkable(world, x, y):
    t = (world.get("world_tile_lookup") or {}).get(f"{x},{y}")
    return bool(t and t.get("walkable", True))


def _roam(world, v):
    z = next((z for z in world.get("outdoor_zones") or ZONES if z["id"] == v.get("zone")), None)
    if not z:
        return False
    rng = random.Random(f"{v['id']}:{world.get('tick', 0)}")
    wp = v.get("waypoint")
    if not wp or (v["x"], v["y"]) == tuple(wp) or rng.random() < SELLER_STEP_EVERY_S / SELLER_NEW_WAYPOINT_S:
        wp = [rng.randint(z["x1"] + 2, z["x2"] - 2), rng.randint(z["y1"] + 2, z["y2"] - 2)]
        v["waypoint"] = wp
    dx, dy = wp[0] - v["x"], wp[1] - v["y"]
    steps = [(1 if dx > 0 else -1, 0)] if dx else []
    steps += [(0, 1 if dy > 0 else -1)] if dy else []
    rng.shuffle(steps)
    for sx, sy in steps:
        nx, ny = v["x"] + sx, v["y"] + sy
        if z["x1"] <= nx <= z["x2"] and z["y1"] <= ny <= z["y2"] and _walkable(world, nx, ny):
            v["x"], v["y"] = nx, ny
            return True
    v["waypoint"] = None
    return False


def _approach(world, v, s):
    """Someone passing close by: "need anything?" -- once in a while per person."""
    tick = world.get("tick", 0)
    radius = s.get("approach_radius", 2)
    seen = v.setdefault("_approached", {})
    for c in (world.get("characters") or {}).values():
        if c.get("alive") is False or c.get("is_workplace_npc") or c.get("off_grid") or c.get("inside_venue"):
            continue
        if c.get("building_id") or c.get("conversation") or c.get("x") is None:
            continue
        if not allowed(c, s) or _dist(c, v["x"], v["y"]) > radius:
            continue
        if tick - seen.get(c["id"], -10 ** 9) < _ticks(APPROACH_COOLDOWN_S / 60):
            continue
        seen[c["id"]] = tick
        line = s.get("approach_line") or "Need anything?"
        v["says"], v["says_until"] = line, tick + _ticks(SAYS_S / 60)
        items = offerings(world, v, c)
        what = ", ".join(f"{lbl} (${p:g})" for _, _, lbl, p in items)
        c["_vendor_offer"] = {"venue": v["id"], "tick": tick}
        _tell(c, f'{v["name"]}, a {str(s.get("name", "seller")).lower()} in {zone_at(world, v["x"], v["y"])["name"]}, '
                 f'comes up to you: "{line}" On offer: {what}. If you want something: '
                 f'(ACTION: visit_place | {v["name"]} | what you want) -- or just keep walking.')
        for k in [k for k, t in seen.items() if tick - t > _ticks(APPROACH_COOLDOWN_S / 60)]:
            seen.pop(k, None)
        return True
    return False


def sweep(world, entry=None):
    tick = world.get("tick", 0)
    for c in (world.get("characters") or {}).values():
        inside = c.get("inside_venue")
        if inside:
            if tick >= (inside.get("until") or 0):
                leave(c, world)
            continue
        if c.get("_venue_trip"):
            _check_trip(c, world)
        elif c.get("_park_walk"):
            _park_walk_tick(c, world)
    relabel = tick - (world.get("_venues_labelled") or -10 ** 9) >= _ticks(LABEL_EVERY_S / 60)
    if relabel:
        world["_venues_labelled"] = tick
    for v in venues(world).values():
        if v.get("kind") == "mobile":
            _seller_tick(world, v)
        elif relabel:                                     # open / closed on the label
            sync_object(world, v)


# ── lots: businesses move in and out ─────────────────────────────────────────────────────────────────────────────────

def _tenant_from_company(world, key, rng):
    biz = ((world.get("definitions") or {}).get("company_templates") or {}).get(key)
    if not biz:
        return None
    lo, hi = (biz.get("cost_range") or [10, 40])[:2]
    price = round((lo + hi) / 2 / 5) * 5 or lo
    reg = (world.get("definitions") or {}).get("name_registry") or {}
    owner = rng.choice(reg.get("family_names") or ["Smith"])
    return {"company_template": key, "name": f"{owner}'s {biz.get('name', key.replace('_', ' ').title())}",
            "opening_hours": biz.get("opening_hours") or {"open": 9, "close": 18},
            "avg_visit_minutes": biz.get("avg_visit_duration_ticks") or 20,
            "services": [{"id": "visit", "name": str(biz.get("service_category") or "a visit").replace("_", " "),
                          "price": price, "duration_minutes": biz.get("avg_visit_duration_ticks") or 20}],
            "model": {"mesh": None, "color": rng.choice(["#16a085", "#d35400", "#2980b9", "#8e44ad", "#27ae60"]),
                      "height": 3},
            "staff": _staff(world, 2, f"{key}:{owner}"), "since_tick": world.get("tick", 0)}


def lease_churn(world, entry=None, rng=None):
    """Once a day: an empty lot may get a business; a business on a lot may leave."""
    rng = rng or random.Random()
    moved = []
    for v in venues(world).values():
        if v.get("kind") != "lot":
            continue
        t = templates(world).get(v["template"]) or {}
        if not v.get("tenant") and rng.random() < t.get("move_in_chance_per_day", 0.08):
            tenant = _tenant_from_company(world, rng.choice(t.get("lease_candidates") or ["cafe"]), rng)
            if tenant:
                v["tenant"], v["available_for_rent"] = tenant, False
                moved.append((v["id"], "in", tenant["name"]))
        elif v.get("tenant") and rng.random() < t.get("move_out_chance_per_day", 0.03):
            moved.append((v["id"], "out", v["tenant"]["name"]))
            v["tenant"], v["available_for_rent"] = None, True
        else:
            continue
        sync_object(world, v)
    if moved:
        apply_map(world, world.get("sim_id", "default"))
        for vid, way, name in moved:
            _emit("BusinessMovedIn" if way == "in" else "BusinessMovedOut", {"venue_id": vid, "name": name})
    return moved


_scheduler.register_recurring(OWNER, sweep, SWEEP_S, offset=1)
_scheduler.register_daily(OWNER + ":leases", lease_churn, at=LEASE_AT_S)
