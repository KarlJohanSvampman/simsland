"""
systems/memory_rollup.py: long-term memory stops growing without end.

Run:   python tests/test_memory_rollup.py
"""
import json, os, sys
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

from systems import memory_rollup as MR
DAY = 86400

# 40 days of an hour's highlights each waking hour: ~640 entries, like a long-running character
ltm = []
for d in range(40):
    for h in range(16):
        t = d * DAY + (7 + h) * 3600
        ltm.append({"id": f"ltm_{t}", "text": f"Day {d} hour {h}: cooked dinner with Robert. It was nice. Then more.",
                    "tick": t, "tags": ["highlights"], "people": ["robert"] if h % 3 == 0 else [], "topics": ["daily_life.food"]})
ltm[20]["importance"] = 0.95
ltm[20]["text"] = "Got the promotion at work!"
ltm[30]["tags"] = ["wedding"]
c = {"id": "k", "name": "Kathleen", "long_term_memory": list(ltm)}
now = 40 * DAY
size0 = len(json.dumps(c["long_term_memory"]))
n = MR.roll_up(c, now)
out = c["long_term_memory"]
check("it shrinks a lot", n > 300 and len(json.dumps(out)) < size0 / 2, (n, len(out), size0, len(json.dumps(out))))
check("the newest entries stay exactly as they were", out[-MR.KEEP_RECENT:] == ltm[-MR.KEEP_RECENT:])
check("the important and milestone ones stay as they were", ltm[20] in out and ltm[30] in out)
days = [m for m in out if m["tags"][0] == "day_summary"]
weeks = [m for m in out if m["tags"][0] == "week_summary"]
check("recent older days become day summaries", days and all(m["tick"] >= now - MR.WEEKS_AFTER_DAYS * DAY for m in days), len(days))
check("old days become week summaries", weeks and all(m["tick"] < now - MR.WEEKS_AFTER_DAYS * DAY + 7 * DAY for m in weeks), len(weeks))
check("a summary keeps people and topics, and says how much it folds", any("robert" in (m.get("people") or []) for m in days)
      and all("daily_life.food" in m.get("topics", []) for m in days + weeks) and sum(m["rolled_up"] for m in days + weeks) == n + len(days) + len(weeks))
check("summary text: the first sentences, short", all(len(m["text"]) < 1000 and m["text"].startswith(("That day:", "That week:")) for m in days + weeks),
      [m["text"][:80] for m in days[:1]])
check("in time order", [m["tick"] for m in out] == sorted(m["tick"] for m in out))
again = MR.roll_up(c, now)
check("nothing more to do right after", again == 0, again)
# keep growing for 30 more days, rolling up daily: it stays bounded
for d in range(40, 70):
    for h in range(16):
        t = d * DAY + (7 + h) * 3600
        c["long_term_memory"].append({"id": f"ltm_{t}", "text": f"Day {d}: something.", "tick": t, "tags": ["highlights"]})
    MR.roll_up(c, (d + 1) * DAY)
check("rolled up daily it stays bounded", len(c["long_term_memory"]) < MR.KEEP_RECENT + MR.KEEP_IMPORTANT + MR.SLACK + 40,
      len(c["long_term_memory"]))
ids = [m["id"] for m in c["long_term_memory"]]
check("one summary per day and per week, however many roll-ups it took", len(ids) == len(set(ids)),
      [i for i in set(ids) if ids.count(i) > 1][:3])
check("a short one is left alone", MR.roll_up({"long_term_memory": ltm[:100]}, now) == 0)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
