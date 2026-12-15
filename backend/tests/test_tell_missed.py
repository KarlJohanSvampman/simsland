"""An expectation they didn't manage (an agreement, a project responsibility, a household chore): they want to tell
whoever it was owed to, and why; again and again: an apology (the user, 2026-12-15).

Run:   python tests/test_tell_missed.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.expectations as E                            # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


raised = []
import systems.conversation_motivation as CM                # noqa: E402
CM.raise_intention = lambda c, world, intention, target_id=None, strength=0, reason="", subject=None, **k: (
    raised.append((c["id"], intention, target_id, reason)) or {"intention": intention})

w = {"characters": {"pam": {"id": "pam", "name": "Pamela Martinez", "age": 15, "household_id": "m"},
                    "rac": {"id": "rac", "name": "Rachel Martinez", "age": 42, "household_id": "m"},
                    "dan": {"id": "dan", "name": "Daniel Martinez", "age": 68, "household_id": "m"},
                    "ann": {"id": "ann", "name": "Anna", "age": 30, "household_id": "x"}}}
pam = w["characters"]["pam"]

agreed = {"template_id": "agr_x", "label": "clean the living room on Sundays", "owed_to": ["rac"], "of_self": True,
          "missed_count": 1, "last_miss_reason": "you were asleep"}
check("an agreement missed: they want to tell the one it was agreed with", E.tell_missed(pam, agreed, w) == ["rac"]
      and raised[-1][1] == "exchange_information" and "asleep" in raised[-1][3])
agreed["missed_count"] = 3
E.tell_missed(pam, agreed, w)
check("missed again and again: they want to make amends", raised[-1][1] == "make_amends")
chore = {"template_id": "do_dishes", "category": "chores", "of_self": True, "missed_count": 1}
check("a household chore: the grown-ups at home", set(E.owed_to(pam, chore, w)) == {"rac", "dan"})
own = {"template_id": "exercise", "category": "health", "of_self": True}
check("their own thing: nobody to tell", E.tell_missed(pam, own, w) == [])

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
