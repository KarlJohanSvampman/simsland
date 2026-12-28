"""systems/romance_intimacy.py: kink ranges and the intimacy agreement judge each time; a libido mismatch is an issue;
a low fulfilment score leads to release alone, raising it, or looking elsewhere; mood and the romance shape the drive.

Run:   python tests/test_romance_intimacy.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.romances as R                                # noqa: E402
import systems.romance_intimacy as RI                       # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


def char(cid, name, traits=(), libido=0.5):
    return {"id": cid, "name": name, "age": 30, "household_id": "h", "building_id": "h", "relationships": {},
            "cognition": {}, "traits": list(traits), "conversation_log": [], "inventory": [],
            "attraction_profile": {"libido": libido}, "libido_state": {"baseline": libido, "tension": 0.2}}


raised = []
import systems.conversation_motivation as CM                # noqa: E402
CM.raise_intention = lambda c, world, intention, target_id=None, **k: raised.append((c["id"], intention, target_id))

w = {"tick": 40 * 86400, "calendar": {"year": 2026, "month": 12, "day": 14, "hour": 22, "minute": 0},
     "characters": {}, "households": {"h": {"home_id": "h"}}}
kai = char("kai", "Kai Berg", ("sexually_confident",), libido=0.95)
lea = char("lea", "Lea Berg", ("shy",), libido=0.1)
kai["sexual_preferences"] = {"kinks": ["bondage", "spanking", "roleplay", "dominance"]}
lea["sexual_preferences"] = {"kinks": []}
for c in (kai, lea):
    w["characters"][c["id"]] = c
R._ask_backstory = lambda world, r: R._plain_backstory(world, r)
for x, y in ((kai, lea), (lea, kai)):
    x["relationships"][y["id"]] = {"labels": ["spouse"]}
R.sync(w)
r = R.find(w, "kai", "lea")

lo_k, hi_k = RI.kink_range(kai)
lo_l, hi_l = RI.kink_range(lea)
check("a kinky, confident one: a threshold above 0 and a high ceiling", lo_k > 0 and hi_k >= 4, (lo_k, hi_k))
check("a shy one with no kinks: no threshold, a low ceiling", lo_l == 0 and hi_l <= 1.5, (lo_l, hi_l))

occ = {"kinkiness": 0, "satisfaction": {"kai": 9.0, "lea": 8.0}}
RI.judge(w, r, occ, {})
check("plain sex: the kinky one can't really get into it (capped)", occ["satisfaction"]["kai"] <= 6.0)
check("... the other is fine", occ["satisfaction"]["lea"] == 8.0)
occ = {"kinkiness": 4, "satisfaction": {"kai": 9.0, "lea": 7.0}}
RI.judge(w, r, occ, {"helpers": ["toys"]})
check("too kinky for her, and toys never agreed: she's uncomfortable, an issue",
      occ["satisfaction"]["lea"] <= 4.5 and any("comfortable" in i["what"] for i in r["issues"]))
check("agreed in a talk: toys and Friday nights go on the agreement",
      RI.note_agreed(w, r, "Let's set aside Friday night for us, and maybe try a toy") and
      "toys" in r["intimacy_agreement"]["helpers"] and r["intimacy_agreement"]["set_times"])
occ = {"kinkiness": 2, "satisfaction": {"kai": 8.0, "lea": 8.0}}
RI.judge(w, r, occ, {"helpers": ["toys"]})
check("an agreed helper lifts it past his threshold: not capped", occ["satisfaction"]["kai"] == 8.0, occ)

r["issues"] = []
random.seed(2)
RI.daily(w, r)
check("very different drives: a mismatch issue", any("more often" in i["what"] for i in r["issues"]))

r["sides"]["lea"]["fulfilment"] = 2.0
r["sides"]["kai"]["fulfilment"] = 2.0
seen = {"alone": 0, "raise": 0, "elsewhere": 0}
for i in range(200):
    seen[RI._low_score_choice({"sexually_confident"}, random)] += 1
check("a confident one with a low score mostly raises it", seen["raise"] > seen["alone"] and seen["raise"] > seen["elsewhere"], seen)
seen = {"alone": 0, "raise": 0, "elsewhere": 0}
for i in range(200):
    seen[RI._low_score_choice({"sex_negative"}, random)] += 1
check("an ashamed one hardly ever says it: release alone", seen["alone"] > 150 and seen["raise"] < 10, seen)
RI._low_score_choice = lambda t, rng: "alone"
RI.daily(w, r)
check("release alone: a bias toward it, and prefers_alone says so (sometimes)",
      r["sides"]["lea"].get("solo_bias") and any(RI.prefers_alone(lea, w) for _ in range(40)))
RI._low_score_choice = lambda t, rng: "raise"
raised.clear()
RI.daily(w, r)
check("raising it: a relationship talk about their sex life", any(x[1] == "relationship_talk" for x in raised))

from systems.libido import tension_rate_per_day             # noqa: E402
kai["states"], usual = {}, tension_rate_per_day(kai, w)
kai["states"] = {"depressed": {"since": 1}}
check("a dark state of mind slows the drive", tension_rate_per_day(kai, w) < 0.8 * usual)
kai["states"] = {"cheerful": {"since": 1}}
check("a cheerful one speeds it", tension_rate_per_day(kai, w) > usual)
r["sides"]["kai"]["contentment"]["affection"] = 2
r["sides"]["kai"]["contentment"]["trust"] = 2
check("resentment and a low score tilt it to release", RI.release_tilt(kai, w) > 0.1)
import systems.libido as L                                  # noqa: E402
kai["libido_state"]["romance_tilt"] = 0.3
kai["libido_state"]["unmet_days"] = 0
check("libido's release share takes the tilt", L.release_share(kai) == 0.5)

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
