"""Clothes in sizes; a body that changes grows out of them; the weight model balances a normal day of eating."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
DEFS = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "simulations", "default", "definitions.json")))
from systems import clothing_size as S
from systems import outfits as O
from systems import wardrobe as WR
from systems import body_composition as BC


def world():
    return {"tick": 2000000, "definitions": {"item_templates": DEFS["item_templates"]},
            "calendar": {"year": 2026, "month": 12, "day": 17, "hour": 9, "minute": 0, "minute_of_day": 540, "weekday": "thursday"},
            "households": {"h": {"id": "h", "members": ["p", "k"], "home_id": "house", "building_ids": ["house"]}},
            "placed_items": {}, "market": {"catalog": {}}}


def person(cid, age, fat, **kw):
    c = {"id": cid, "name": f"{cid.upper()} Carter", "age": age, "sex": "male", "household_id": "h", "building_id": "house",
         "inventory": [], "traits": [], "body_composition": {"body_fat_level": fat}, "occupation": "none"}
    c.update(kw)
    return c


# sizes
assert S.size_for(person("a", 35, 0.35)) == "M"
assert S.size_for(person("a", 35, 0.75)) == "XXL"
assert S.size_for(person("a", 35, 0.35, build="stocky")) == "L"
assert S.size_for(person("a", 8, 0.3)) == "K8"
assert S.size_for(person("a", 8, 0.65)) == "K10"
print("sizes ok")

# a closet in their size; putting on weight, the jeans get tight, then don't go on
w = world()
p = person("p", 35, 0.35, dependents=["k"])
k = person("k", 8, 0.3)
w["characters"] = {"p": p, "k": k}
WR.ensure_closet(w, p)
WR.ensure_closet(w, k)
assert all(i.get("fit_size") == "M" for i in p["closet"] if S.sized(i))
WR.dress(w, p)
assert O.fits(p, "errand")[0]
p["body_composition"]["body_fat_level"] = 0.5          # L: tight
legs = p["worn"]["legs"]
assert S.fit_word(p, legs) == "tight" and S.wearable(p, legs)
assert O.effective_style(legs, p) < O.effective_style(legs)
p["body_composition"]["body_fat_level"] = 0.65         # XL: too small
ok, why = O.fits(p, "errand")
assert not ok and "doesn't fit" in why, why
assert not O.options(p, w, "errand")                    # nothing left that goes on
S.check(p, w)
assert p["_outgrown"]["size"] == "XL" and any(x.get("source") == "clothes_size" for x in p.get("wants") or [])
assert "don't fit any more" in S.prompt_line(p, w)
print("outgrown ok")

# a child grows: the parent's shopping list, in the child's size, into the child's closet
k["age"] = 11
S.check(k, w)
want = next(x for x in p["wants"] if x.get("for_id") == "k")
assert want["fit_size"] == "K12" and "for K" in want["what"], want
assert "grown out of" in S.prompt_line(p, w)
bought = {"id": "item_jeans_blue_new", "template_id": "jeans_blue", "slot": "legs", "name": "Blue Jeans",
          "location": "pocket", "for_id": "k", "fit_size": "K12"}
p["inventory"].append(bought)
WR.put_away_new(w, p)
assert bought in k["closet"] and bought["owner_id"] == "k" and bought["fit_size"] == "K12" and bought not in p["closet"]
assert S.wearable(k, bought)
print("child ok")

# the weight model: an ordinary day (hunger kept in check) is about even; a feast gains, picking loses
c = person("c", 30, 0.35)
for _ in range(4):
    BC.record_calories_in(c, 0.5)                       # 4 ordinary meals by nutrition: 4 x 480 kcal
assert 90 <= c["body_composition"]["calories_in_today"] <= 100, c["body_composition"]
c2 = person("c2", 30, 0.35)
BC.record_calories_in(c2, 0.5, calories=3200)
assert c2["body_composition"]["calories_in_today"] == 160
# the once-off: starved to the floor by the old calibration -> a body back
w2 = world()
w2["characters"] = {"x": person("x", 40, 0.05, physical_traits=["underweight"])}
S.reseed_body_fat(w2)
x = w2["characters"]["x"]
assert 0.12 <= x["body_composition"]["body_fat_level"] <= 0.8 and "underweight" not in x["physical_traits"]
S.reseed_body_fat(w2)
print("all passed")
