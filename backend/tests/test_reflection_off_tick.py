"""
Reflections don't hold up the tick (systems/reflection.py; live 2026-11-28 each one held it ~3 s and came to nothing):
the model call goes to systems/bg_llm with plain data, and the answer is applied to the character when it's back --
a social reflection to their model of the other person, an opinion to their opinions.

Run inside the backend container:   python tests/test_reflection_off_tick.py
"""
import os, sys, json, time
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

from systems import bg_llm
submitted, results = {}, {}
bg_llm.submit = lambda key, fn, *args: submitted.setdefault(key, (fn, args))
bg_llm.take = lambda key: (key in results, results.get(key))
import brain.agent_wake as aw
aw.wake_at = lambda *a, **k: None
import systems.reflection as R

a = {"id": "a", "name": "Rebecca", "traits": ["warm"], "emotion": "angry", "relationships": {}, "memories": []}
b = {"id": "b", "name": "Chris", "traits": ["playful"]}
w = {"tick": 100, "characters": {"a": a, "b": b}}
a["pending_reflections"] = [{"type": "conversation", "target_id": "b", "scheduled_tick": 50,
                             "observations": [{"text": "He ignored me.", "emotional_weight": 0.5}]},
                            {"type": "form_opinion", "topic": "remote work", "scheduled_tick": 60}]
t0 = time.perf_counter()
R.process_reflections(a, w)
check("due reflections don't wait for the model", time.perf_counter() - t0 < 0.5)
check("both sent off as model calls", len(submitted) == 2 and len(a.get("_reflection_jobs") or []) == 2, submitted.keys())
check("...with plain data only", all(json.dumps(args) for fn, args in submitted.values()))
k_social = next(k for k in submitted if ":social:" in k)
k_op = next(k for k in submitted if ":opinion:" in k)
results[k_social] = {"summary": "He brushes me off.", "trust_shift": -3, "respect_shift": 0, "fear_shift": 0,
                     "attraction_shift": 0, "perceived_traits": ["dismissive"]}
results[k_op] = {"stance": 0.6, "confidence": 0.5, "reasoning": "Saves the commute.", "relevant_values": []}
w["tick"] = 130
R.process_reflections(a, w)
model = (a.get("social_models") or a.get("social_model") or {}).get("b") or {}
check("the social reflection lands on her model of him", model.get("summary") == "He brushes me off." and "dismissive" in model.get("perceived_traits", []), a.get("social_models"))
from brain.opinions import get_current_opinion
check("the opinion lands in her opinions", get_current_opinion(a, "remote work") is not None, a.get("opinions"))
check("nothing left waiting", not a.get("_reflection_jobs"))

print()
print("ALL PASSED" if not failures else f"{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
