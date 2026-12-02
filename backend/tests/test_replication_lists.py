"""
core/replication.py, 2026-12-02: big lists go as deltas, server-only keys stay in the core.

A Publisher writes to a fake Redis; every frame is applied to a replica dict with apply_frame, and the replica must
equal the core's world (minus the server-only keys) after each one.

  - a long list that grew (long_term_memory) goes as {"drop": 0, "add": [the new ones]}, not whole
  - a capped log that drops its oldest as it takes a new one goes as {"drop": 1, "add": [1]}
  - a list changed in the middle goes whole
  - after a snapshot, a list's first change goes whole (the snapshot may hold a newer list than the frames had sent)
  - a replica whose list doesn't match the delta bootstraps again rather than splicing wrong
  - memory_trace and the LLM sessions never reach the replica, not in the snapshot, not in frames

Run:   python tests/test_replication_lists.py
"""
import copy, json, os, sys, zlib
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

from core import replication as rep

class FakeRedis:
    def __init__(self): self.kv, self.stream = {}, []
    def get(self, k): return self.kv.get(k)
    def set(self, k, v, **kw): self.kv[k] = v
    def delete(self, *ks): [self.kv.pop(k, None) for k in ks]
    def xadd(self, name, fields, **kw): self.stream.append(fields["p"])
    def pipeline(self): return self
    def execute(self): pass
rep._static_keys = lambda: set()                 # no map, no database in this test
fake = FakeRedis()
rep.r = fake
rep._rb = fake
pub = rep.Publisher(rep.Channel("test:lists"))
pub.subscribers_alive = lambda: 1
pub._is_owner = lambda: True
pub._write_static = lambda world, force=False: None

def mem(i): return {"id": f"m{i}", "text": f"memory number {i}", "tick": i, "importance": 0.5}
w = {"tick": 100, "environment": {"t": 1}, "characters": {"a": {
    "id": "a", "name": "Ann", "x": 1, "long_term_memory": [mem(i) for i in range(300)],
    "conversation_log": [{"id": f"c{i}", "with": "b", "lines": ["hi"] * 5} for i in range(60)],
    "memory_trace": [{"t": i} for i in range(50)], "llm_session": {"history": ["secret prompt"] * 10},
    "examine_llm_sessions": [{"x": 1}] * 20}}}

def publish(force=True):
    w["tick"] += 1
    if force:
        pub.force_full()
    n = len(fake.stream)
    pub.publish("t", w, {"chars": {"a"}})
    return [json.loads(f) for f in fake.stream[n:]]

def core_view():
    v = copy.deepcopy(w)
    for c in v["characters"].values():
        for k in rep.REPLICA_SKIP_CHAR_KEYS:
            c.pop(k, None)
    return v

publish()
snap = json.loads(zlib.decompress(fake.kv[pub.ch.snap]))
replica = copy.deepcopy(snap)
check("the snapshot leaves the server-only keys out", "memory_trace" not in replica["characters"]["a"]
      and "llm_session" not in replica["characters"]["a"] and "examine_llm_sessions" not in replica["characters"]["a"]
      and len(replica["characters"]["a"]["long_term_memory"]) == 300)

def step(mutate, force=True):
    mutate(w["characters"]["a"])
    frames = publish(force)
    for f in frames:
        rep.apply_frame(replica, f)
    return frames

def agrees():
    a, b = core_view()["characters"]["a"], replica["characters"]["a"]
    return a == b

# the first change of a list after the snapshot goes whole (the publisher forgot its items at the snapshot)
fr = step(lambda c: c["long_term_memory"].append(mem(300)))
p = fr[0]["chars"]["a"]
check("first change after a snapshot: whole", "long_term_memory" in p and "__ops__" not in p and agrees())

# now it grows: a delta with only the new ones
fr = step(lambda c: c["long_term_memory"].extend([mem(301), mem(302)]))
p = fr[0]["chars"]["a"]
op = (p.get("__ops__") or {}).get("long_term_memory")
check("long_term_memory grew: a delta with just the two new ones", op and op["drop"] == 0 and len(op["add"]) == 2
      and "long_term_memory" not in p and agrees(), p.keys())
check("... a few hundred bytes, not the whole list", len(json.dumps(fr[0])) < 2000, len(json.dumps(fr[0])))

# a capped log: drops its oldest as it takes a new one
step(lambda c: c["conversation_log"].append({"id": "c60", "with": "b", "lines": ["x"]}))   # seeds it (first change: whole)
def capped(c):
    c["conversation_log"].append({"id": "c61", "with": "b", "lines": ["y"]})
    del c["conversation_log"][0]
fr = step(capped)
op = (fr[0]["chars"]["a"].get("__ops__") or {}).get("conversation_log")
check("a capped log: drop 1, add 1", op and op["drop"] == 1 and len(op["add"]) == 1 and agrees(), op)

# changed in the middle: whole
def middle(c):
    c["long_term_memory"][100] = {**c["long_term_memory"][100], "importance": 0.99}
fr = step(middle)
p = fr[0]["chars"]["a"]
check("changed in the middle: whole", "long_term_memory" in p and agrees())

# a roll-up that shrinks it from the front and adds summaries: whole or delta, the replica agrees either way
def rolled(c):
    c["long_term_memory"] = [{"id": "sum", "text": "That day: lots."}] + c["long_term_memory"][150:]
fr = step(rolled)
check("rolled up: the replica agrees", agrees())

# server-only keys change: nothing for them in the frame
fr = step(lambda c: (c["memory_trace"].append({"t": 99}), c["llm_session"]["history"].append("more")))
check("server-only keys changing send nothing", not fr or not any(k in (fr[0].get("chars") or {}).get("a", {})
                                                                 for k in ("memory_trace", "llm_session")), fr[:1])
step(lambda c: c.update(x=2))
check("... and nothing deletes them on the replica either", replica["characters"]["a"].get("x") == 2
      and "__deleted__" not in json.dumps(fake.stream[-1]))

# a replica that doesn't have the list the delta was made against: bootstrap, don't splice
step(lambda c: c["long_term_memory"].append(mem(500)))           # seeds after the rolled (whole) change
bad = copy.deepcopy(replica)
bad["characters"]["a"]["long_term_memory"].pop()
w["characters"]["a"]["long_term_memory"].append(mem(501))
fr = publish()
try:
    rep.apply_frame(bad, fr[0])
    check("a mismatched delta asks for a resync", False, "applied")
except rep.NeedResync:
    check("a mismatched delta asks for a resync", True)
rep.apply_frame(replica, fr[0])
check("... while a matching replica splices it", agrees())

# a snapshot in between: the next change goes whole again
pub._write_snapshot(w)
fr = step(lambda c: c["long_term_memory"].append(mem(502)))
check("after a snapshot the next change goes whole", "long_term_memory" in fr[0]["chars"]["a"] and agrees())

check("counts deltas", pub.stats["list_deltas"] >= 3, pub.stats)
rp = pub.report()
check("report: bytes per key, deltas marked", any(k.endswith("(delta)") for k in rp["sent_by_key"]), rp["sent_by_key"])

# the list-delta finder
check("delta: append", rep._list_delta([1, 2, 3], [1, 2, 3, 4]) == (0, 3))
check("delta: drop and append", rep._list_delta([1, 2, 3], [2, 3, 4, 5]) == (1, 2))
check("delta: nothing in common", rep._list_delta([1, 2, 3], [7, 8]) is None)
check("delta: changed inside", rep._list_delta([1, 2, 3], [1, 9, 3, 4]) is None)
check("delta: emptied", rep._list_delta([1, 2], []) is None)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
