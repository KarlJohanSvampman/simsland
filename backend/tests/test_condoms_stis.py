"""systems/condoms.py and systems/stis.py: a condom is a real thing that runs out and is bought again; a used one can be
found and guessed at; STIs are carried unknowing, passed on unprotected, found by the doctor, and can expose an affair.

Run:   python tests/test_condoms_stis.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.romances as R                                # noqa: E402
import systems.condoms as C                                 # noqa: E402
import systems.stis as S                                    # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


def char(cid, name, age, hh, sex="female"):
    return {"id": cid, "name": name, "age": age, "household_id": hh, "building_id": hh, "relationships": {},
            "active_intentions": [], "cognition": {}, "traits": [], "conversation_log": [], "inventory": [], "sex": sex}


def label(a, b, *ls):
    for x, y in ((a, b), (b, a)):
        rel = x["relationships"].setdefault(y["id"], {})
        rel.setdefault("labels", []).extend(l for l in ls if l not in rel.get("labels", []))


def staged(c):
    return " ".join(c["cognition"].get("staged_knowledge") or [])


raised = []
import systems.conversation_motivation as CM                # noqa: E402
CM.raise_intention = lambda c, world, intention, **k: raised.append((c["id"], intention, k.get("target_id")))

w = {"tick": 30 * 86400, "calendar": {"year": 2026, "month": 12, "day": 14, "hour": 22, "minute": 0},
     "characters": {}, "households": {"h1": {"home_id": "h1", "members": []}, "h2": {"home_id": "h2", "members": []}},
     "definitions": {}}
pat = char("pat", "Patrick Moore", 29, "h1", "male")
mar = char("mar", "Margaret Moore", 28, "h1")
dan = char("dan", "Daniel Martinez", 40, "h2", "male")
teen = char("pam", "Pamela Martinez", 16, "h2")
mom = char("rac", "Rachel Martinez", 42, "h2")
teen["parent_ids"] = ["rac"]
for c in (pat, mar, dan, teen, mom):
    w["characters"][c["id"]] = c
R._ask_backstory = lambda world, r: R._plain_backstory(world, r)
label(pat, mar, "spouse")
R.sync(w)
r = R.find(w, "pat", "mar")

# ── condoms ──
check("no pack, nothing at hand", C.at_hand(w, pat, mar) == (None, None))
R.protection_for = lambda world, r, a, b: "condom"
sess = {}
R.on_sex_started(w, pat, mar, sess)
check("wanted one, had none: none this time, noted they're out",
      sess["protection"] == "none" and pat.get("_needs_condoms") and "corner store" in staged(pat))
mar["_needs_condoms"] = False
w["characters"]["pat"]["inventory"].append({"id": "wallet", "object_type": "wallet", "states": {"cash": 50.0}, "cash": 50.0})
line = C.restock(pat, w)
check("a shopping trip: a pack bought", line and C.left(pat) == C.PACK_USES and not pat.get("_needs_condoms"), line)
sess = {}
R.on_sex_started(w, pat, mar, sess)
check("with a pack at home: one used", sess["protection"] == "condom" and C.left(pat) == C.PACK_USES - 1
      and sess.get("condom_owner") == "pat")
pat["inventory"][-1]["uses"] = 1
sess = {}
R.on_sex_started(w, pat, mar, sess)
check("the last one: the pack is gone and he'll buy more", C.left(pat) == 0 and pat.get("_needs_condoms"))

# a used one left behind and found
sess = {"place": "bed", "pace": "ordinary", "reasons": {"pat": "closeness", "mar": "closeness"}}
random.seed(3)
C.leave_used(w, sess, pat, mar, pat)
u = w["used_condoms"][-1]
check("a used one left behind, with whose and where", u["by"] == ["pat", "mar"] and u["building_id"] == "h1")

# Pamela's: her mother finds it -> asks questions
pam_used = {"id": "u2", "building_id": "h2", "room_id": "r", "where": "bin", "by": ["pam", "dan"], "owner": "pam",
            "tick": w["tick"], "found_by": []}
random.seed(1)
C.guess = lambda world, f, u: ["pam"]
what = C.found(w, mom, pam_used)
check("a parent who finds her teen's: asks questions", what == "parent_asks" and raised[-1][:2] == ("rac", "test_boundaries"))

# Margaret finds one she and Patrick didn't use (they've used none lately): she suspects him
other_used = {"id": "u3", "building_id": "h1", "room_id": "r", "where": "elsewhere", "by": ["pat", "dan"], "owner": "pat",
              "tick": w["tick"], "found_by": []}
C.guess = lambda world, f, u: ["pat"]
r["occasions"] = []
what = C.found(w, mar, other_used)
check("a partner who didn't use one suspects an affair",
      what == "suspects" and "pat" in r["sides"]["mar"]["suspects"] and raised[-1][1] == "resolve_tension")

# ── STIs ──
S.infect(w, dan, "std_chlamydia")
dan["sti"]["std_chlamydia"]["silent"] = False
label(pat, dan, "affair")
R.sync(w)
a = R.find(w, "pat", "dan")
random.seed(0)
S.KEYS["std_chlamydia"] = (1.0, (7, 21), 0.0)              # always passes on, for the test
S.after_sex(w, pat, dan, "none")
check("unprotected with a carrier: passed on, unknown", "std_chlamydia" in S.carried(pat)
      and not S.carried(pat)["std_chlamydia"]["known"] and "std_chlamydia" not in pat.get("physical_health", []))
S.after_sex(w, pat, mar, "condom")
S.KEYS["std_chlamydia"] = (0.0, (7, 21), 0.0)
S.after_sex(w, pat, mar, "condom")
st = S.carried(pat)["std_chlamydia"]
w["tick"] = st["symptoms_at"] + 1
S.sweep(w)
check("symptoms after some days: on the health list, a doctor's visit asked for",
      "std_chlamydia" in pat["physical_health"] and pat["health_state"]["doctor_visits_needed"] >= 1)
r["occasions"] = [{"tick": w["tick"] - 86400, "protection": "none"}]
trust_mar = r["sides"]["mar"]["contentment"]["trust"]
new = S.diagnosed(w, pat)
check("the doctor names it", new == ["std_chlamydia"] and S.carried(pat)["std_chlamydia"]["known"])
check("his wife is told to get tested", mar.get("_sti_test") and "get tested" in staged(mar))
check("she knows it didn't come from her: suspects him, trust down",
      "pat" in r["sides"]["mar"]["suspects"] and r["sides"]["mar"]["contentment"]["trust"] < trust_mar)
check("it came from his affair partner: the affair comes out",
      any(s["partner_knows"] == "found_out" for s in r["sides"]["pat"]["secrets"]))
pat["physical_health"].remove("std_chlamydia")             # treated
S.sweep(w)
check("treated: gone", "sti" not in pat)

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
