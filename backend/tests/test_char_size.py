"""A character's history doesn't grow without end (2026-12-16: Anthony at 2.2 MB)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from brain import opinions as OP
from systems import char_size as CS

c = {}
# small talk makes no opinion; a real topic does, with its reasoning cut short
OP.update_opinion(c, "checking in -- how they're doing, what they did yesterday", 1, 1, "x" * 2000, [], 1)
OP.update_opinion(c, "Garden Issues", 0.5, 0.6, "y" * 2000, ["family"], 2)
assert list(c["opinions"]) == ["Garden Issues"] and len(c["opinions"]["Garden Issues"][0]["reasoning"]) == OP.REASONING_CHARS
assert OP.is_topic("taxes") and not OP.is_topic("good morning") and not OP.is_topic("x" * 200)
# the topic count is capped; political topics always stay
c["opinions"]["taxes"] = [{"tick": 0, "stance": 0.1}]
for i in range(OP.TOPICS_KEPT + 20):
    OP.update_opinion(c, f"topic {i}", 0, 0.5, "r", [], 100 + i)
assert len(c["opinions"]) <= OP.TOPICS_KEPT and "taxes" in c["opinions"] and "topic 0" not in c["opinions"]

# slimming an old, bloated character
old = {"opinions": {"checking in -- plans": [{"reasoning": "z"}], "the Romans": [{"tick": 1, "reasoning": "w" * 5000}] * 9},
       "choice_log": [{"tick": i, "options": ["move"] * 60} for i in range(40)],
       "long_term_memory": [{"id": i, "text": "t"} for i in range(CS.LTM_KEPT + 50)],
       "relationships": {"b": {"_noted_log": [[1, "x", "y"]] * 40, "envy_reminders": [{}] * 30}}}
assert CS.slim(old) > 0
assert "checking in -- plans" not in old["opinions"] and len(old["opinions"]["the Romans"]) == OP._OPINION_HISTORY_CAP
assert all(len(e["reasoning"]) <= OP.REASONING_CHARS for e in old["opinions"]["the Romans"])
assert isinstance(old["choice_log"][0]["options"], int) and isinstance(old["choice_log"][-1]["options"], list)
assert len(old["long_term_memory"]) == CS.LTM_KEPT and old["long_term_memory"][-1]["id"] == CS.LTM_KEPT + 49
assert len(old["relationships"]["b"]["_noted_log"]) == CS.NOTED_KEPT
assert CS.slim(old) == 0                                   # once trimmed, nothing more
print("all passed")
