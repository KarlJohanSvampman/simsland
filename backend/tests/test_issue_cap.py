"""social/issues.py: at most MAX_OPEN open issues per person, the least pressing going quiet; issues not talked about
go quiet; the same subject twice merges; one-person issues are matched (live 2026-12-14: 199 of 212 open, none quiet).

Run:   python tests/test_issue_cap.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from social import issues as I                              # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


DAY = 86400
w = {"tick": 100 * DAY, "characters": {k: {"id": k, "name": n, "relationships": {}} for k, n in
                                        (("pam", "Pamela Martinez"), ("rac", "Rachel Martinez"), ("dan", "Daniel Martinez"))}}
w["_issues_tidied"] = True

subjects = [("the dishes", "personal_habit"), ("whose turn it is", "competition"), ("her phone use", "other"),
            ("the car", "household_responsibility"), ("money for the trip", "financial_dispute"),
            ("the lie about Friday", "dishonesty"), ("reading her diary", "betrayal"),
            ("locking her door", "interpersonal_boundary")]
made = []
for subj, cat in subjects:
    w["tick"] += 3600
    i, created = I.find_or_open(w, ["pam", "rac"], subj, cat)
    made.append(i)
check("never more than MAX_OPEN open for one person", len(I.open_for(w, "pam")) == I.MAX_OPEN, len(I.open_for(w, "pam")))
quiet = [i for i in made if i["status"] == "dormant"]
check("the least pressing went quiet (habits and the like, not a betrayal)", len(quiet) == 2
      and {i["category"] for i in quiet} <= {"personal_habit", "competition", "other"}, [(i["subject"], i["category"]) for i in quiet])
check("... set aside, not resolved", all(i["events"][-1]["what"] == "set aside" for i in quiet))
again, created = I.find_or_open(w, ["pam", "rac"], quiet[0]["subject"], quiet[0]["category"])
check("raised again: it comes back, something else makes room", not created and again["status"] == "reopened"
      and len(I.open_for(w, "pam")) == I.MAX_OPEN)

own1, c1 = I.find_or_open(w, ["dan"], "Daniel's distant behaviour", "relationship_problem")
own2, c2 = I.find_or_open(w, ["dan"], "Daniel's distant behavior lately", "relationship_problem")
check("one-person issues: the same subject is matched, not opened twice", c1 and not c2 and own1 is own2)

w["tick"] += 6 * DAY
I.tick_dormancy(w)
check("not talked about for days: it goes quiet", all(i["status"] == "dormant" for i in made if i["status"] != "resolved"))
check("ranked for the prompt: the most pressing first", I.ranked_between(w, "pam", "rac")[0]["category"] == "betrayal")

# the one-off tidy: duplicates merged
w2 = {"tick": 50 * DAY, "characters": w["characters"]}
a = I.open_issue(w2, "the mess left lying around", "household_responsibility", ["pam", "rac"])
a["conversation_ids"] = ["c1"]
w2["tick"] += DAY
b = I.open_issue(w2, "mess left lying around the living room", "household_responsibility", ["pam", "rac"])
b["conversation_ids"] = ["c2"]
I.tick_dormancy(w2)
check("tidy: the same subject merged into the older one", b["status"] == "resolved" and a["status"] != "resolved"
      and a["conversation_ids"] == ["c1", "c2"])

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
