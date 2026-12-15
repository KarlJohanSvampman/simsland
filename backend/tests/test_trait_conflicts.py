"""Contradicting traits / beliefs: prevented, and fixed on existing characters -- with the live cast (2026-12-15).
Run: python tests/test_trait_conflicts.py"""
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import trait_conflicts as TC

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFS = json.load(open(os.path.join(ROOT, "simulations", "default", "definitions.json")))
W = {"tick": 1, "definitions": DEFS}

anthony = {"id": "a", "traits": ["cognition_selfaware", "disciplined", "controlling", "aggressive"],
           "personality_traits": ["judgmental", "nonconformist", "exercise_social_only", "loyal", "sexually_insecure",
                                  "confident", "conformist", "perceptive"], "held_beliefs": ["agnostic", "fascism"]}
TC.clean(anthony, W)
assert "fascism" in anthony["held_beliefs"] and "nonconformist" not in anthony["personality_traits"]
assert "conformist" in anthony["personality_traits"], anthony

rebecca = {"id": "r", "traits": ["cognition_balanced", "low_libido", "cynical", "dishonest", "exercise_consistent",
                                 "validation_seeking"],
           "personality_traits": ["loyal", "judgmental", "fair", "nonconformist", "sexually_insecure", "conformist",
                                  "perceptive"], "held_beliefs": ["atheist", "reincarnation"]}
TC.clean(rebecca, W)
assert "conformist" in rebecca["personality_traits"] and "nonconformist" not in rebecca["personality_traits"]  # newer wins

daniel = {"id": "d", "traits": ["cognition_selfaware", "courageous", "tactful", "perceptive", "conformist"],
          "personality_traits": ["exercise_consistent", "low_libido", "dishonest", "validation_seeking", "fair", "cynical",
                                 "charismatic", "nonconformist", "cognition_balanced"], "held_beliefs": ["atheist", "democracy"]}
TC.clean(daniel, W)
assert "conformist" in daniel["traits"] and "nonconformist" not in daniel["personality_traits"]      # innate wins
assert "cognition_balanced" not in daniel["personality_traits"]                                     # one cognition core

rachel = {"id": "ra", "traits": ["cognition_balanced", "loyal", "judgmental", "sexually_insecure", "exercise_consistent",
                                 "conformist"], "personality_traits": ["organized", "exercise_social_only", "cognition_selfaware"],
          "held_beliefs": ["hindu", "democracy"]}
TC.clean(rachel, W)
assert rachel["personality_traits"] == ["organized"], rachel
assert any(e["removed"] for e in rachel["trait_log"]) and "only one" in rachel["trait_log"][0]["why"]

# a nonconformist with fascism and nothing else authoritarian about them: the belief goes
pat = {"id": "p", "traits": ["cognition_selfaware", "nonconformist", "forgetful"], "personality_traits": [],
       "held_beliefs": ["muslim", "fascism"]}
TC.clean(pat, W)
assert pat["held_beliefs"] == ["muslim"] and pat["_mentality_pending"]

# clean twice: nothing more
assert TC.clean(anthony, W) == [] and TC.clean(daniel, W) == []

# learning a trait replaces its opposite; a clashing belief doesn't take
x = {"id": "x", "traits": ["calm"], "personality_traits": ["conformist"], "held_beliefs": ["anarchism"]}
TC.admit(x, "nonconformist", W)
assert "conformist" not in x["personality_traits"]
assert not TC.belief_ok({"traits": ["nonconformist"]}, "fascism", DEFS)

# generation: never contradicting picks
from systems.trait_chance import weighted_trait_pick
pool = {k: v for k, v in DEFS["trait_templates"].items() if not k.startswith("_")}
random.seed(4)
for _ in range(300):
    got = weighted_trait_pick(pool, {"sex": "male", "age": 30, "traits": []}, "balanced", 4, existing=[])
    assert all(TC.pick_ok([g for g in got if g != t], t) for t in got), got
print("all passed")
