"""Friendship that grows, fades and is named the way it does between people (2026-12-16)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from systems import relationship_balance as RB
from brain.relationships import ensure_relationship, apply_interaction, normalize_relationship


def P(i, age, hh, **kw):
    c = {"id": i, "name": i.title(), "age": age, "household_id": hh, "relationships": {}}
    c.update(kw)
    return c


pat, alex, marg, reb, ant = P("pat", 29, "moore"), P("alex", 6, "carter"), P("marg", 28, "moore"), \
    P("reb", 34, "carter"), P("ant", 36, "carter")
w = {"tick": 10 * 86400, "characters": {c["id"]: c for c in (pat, alex, marg, reb, ant)}}
RB.set_day(w)

# a day of jokes doesn't make a best friend: at most DAILY_GAIN (+ the day's first small gain) from where it started
f0 = float(ensure_relationship(pat, "marg").get("friendship") or 0)
for _ in range(40):
    apply_interaction(pat, marg, "joke")
f = pat["relationships"]["marg"]["friendship"]
assert f <= f0 + RB.DAILY_GAIN + 2.01, (f0, f)
w["tick"] += 86400
RB.set_day(w)
for _ in range(40):
    apply_interaction(pat, marg, "joke")
assert pat["relationships"]["marg"]["friendship"] <= f0 + 2 * RB.DAILY_GAIN + 4.01
# diminishing: at 80 a day brings little
r = ensure_relationship(reb, "x")
w["tick"] += 86400
RB.set_day(w)
r["friendship"] = 80
normalize_relationship(r)
r["friendship"] = 100
normalize_relationship(r)
assert r["friendship"] <= 80 + RB.DAILY_GAIN * 0.2 + 0.01, r["friendship"]
# losses aren't held back
r["friendship"] = 20
normalize_relationship(r)
assert r["friendship"] == 20

# an adult and someone else's child: capped, no romance; their own family isn't
pa = ensure_relationship(pat, "alex")
RB.stamp_limits(w)
assert pa["_cap"] == RB.CHILD_CAP and pa.get("_no_romance")
pa["friendship"] = 100
pa["attraction"] = 70
normalize_relationship(pa)
assert pa["friendship"] <= RB.CHILD_CAP and pa["attraction"] == 0
ant["relationships"]["alex"] = {"kinship": "parent"}
alex["relationships"]["ant"] = {"kinship": "child"}
RB.stamp_limits(w)
assert ant["relationships"]["alex"].get("_cap") is None

# labels: love-and-fighting is "conflicted"
assert RB.state_for({"hostility": 70, "friendship": 99}) == "conflicted"
assert RB.state_for({"hostility": 70, "friendship": 10}) == "enemy"
assert RB.state_for({"attraction": 80, "_no_romance": True, "friendship": 40}) == "friend"

# fading in game time: not seen for a week -> drifts back; family barely
rm = ensure_relationship(reb, "marg")
rm.update(friendship=60, last_interaction_tick=w["tick"])
rk = ensure_relationship(reb, "alex")
rk.update(friendship=90, kinship="parent", last_interaction_tick=w["tick"])
w["tick"] += 7 * 86400
RB.fade_daily(w)
assert rm["friendship"] < 60 and rk["friendship"] > 89.5, (rm["friendship"], rk["friendship"])

# together: same building and dealt with each other in the last hour
pat["building_id"], marg["building_id"] = "h1", "h1"
ensure_relationship(pat, "marg")["last_interaction_tick"] = w["tick"] - 100
assert RB.together(pat, marg, w)
reb["building_id"] = "h2"
assert not RB.together(pat, reb, w)

# recalibration: inflated, no history -> lowered; history keeps it; family untouched; designation follows
w2 = {"tick": 1000, "characters": {}}
a, b, k = P("a", 30, "x"), P("b", 30, "y"), P("k", 8, "x")
a["relationships"] = {"b": {"friendship": 100, "designation": "close_friend", "positive_interactions": 2,
                            "negative_interactions": 6, "familiarity": 100},
                      "k": {"friendship": 95, "kinship": "parent", "designation": "close_friend"}}
b["relationships"] = {"a": {"friendship": 70, "positive_interactions": 30, "negative_interactions": 0, "familiarity": 60}}
w2["characters"] = {"a": a, "b": b, "k": k}
assert RB.recalibrate(w2) >= 1 and RB.recalibrate(w2) == 0
assert a["relationships"]["b"]["friendship"] < 30 and a["relationships"]["b"]["designation"] in ("acquaintance", "stranger")
assert a["relationships"]["k"]["friendship"] == 95
assert b["relationships"]["a"]["friendship"] > 60
print("all passed")
