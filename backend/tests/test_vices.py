"""Vices while away count (the user, 2026-12-15): drinking and smoking build the addiction, drugs too; gambling and
partying are counted, and when they're hidden from the family.

Run:   python tests/test_vices.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.vices as V                                   # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


w = {"tick": 500, "sim_time": 1000.0, "definitions": {"addiction_templates": {
    "alcohol": {"threshold": 6, "cooldown_hours": 12}, "cigarettes": {"threshold": 5}, "cannabis": {"threshold": 5},
    "cocaine": {"threshold": 3}, "amphetamines": {"threshold": 3}}}}
c = {"id": "pat"}
V.note_events(c, w, [{"activity": "drink_heavily"}, {"activity": "smoke"}, {"activity": "gamble", "lie_id": "l1"},
                     {"activity": "party_late"}, {"activity": "secret_meeting"}])
check("a heavy night: alcohol counted (twice)", c["addictions"]["alcohol"]["usages"] == 2)
check("a smoke: cigarettes counted", c["addictions"]["cigarettes"]["usages"] == 1)
check("gambling counted, and that it was hidden", c["vices"]["gambling"] == {"times": 1, "first_tick": 500, "secret_times": 1,
                                                                             "last_tick": 500}, c["vices"].get("gambling"))
check("partying counted, not hidden", c["vices"]["partying"]["times"] == 1 and c["vices"]["partying"]["secret_times"] == 0)
check("an affair isn't a vice", "secret_meeting" not in c["vices"])
random.seed(1)
got = V.note(c, w, "use_drugs")
check("drugs: one of the drugs, counted", got in V.DRUGS and c["addictions"][got]["usages"] >= 1)

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
