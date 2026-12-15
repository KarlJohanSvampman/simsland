"""A work shift's story is asked for when the shift starts (a bg_llm worker writes it) and used on the return; the tick never
waits for it (live, 2026-12-15: 'LLM call on the TICK THREAD took 3.0s'). Run: python tests/test_llm_off_tick.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.bg_llm as bg
import systems.offgrid as og

box, asked = {}, []


def submit(key, fn, *args):
    asked.append((key, fn.__name__, args))
    return True


bg.submit = submit
bg.take = lambda k: (True, box.pop(k)) if k in box else (False, None)
og._work_roster = lambda c, w: [{"id": "x", "name": "Ann", "role": "colleague", "reputation": 0, "dependency": 0}]


def person():
    return {"id": "p", "name": "Pat", "job": {"title": "clerk"}}


c, w = person(), {"tick": 500, "characters": {}}
og.request_shift_story(c, w, 8 * 60)
assert asked and asked[0][1] == "beats_blocking" and asked[0][2][2] == 8, asked
key = c["_shift_story"]["key"]

# it came back: used as written
box[key] = [{"hour": i + 1, "text": f"LLM hour {i}", "notable": False} for i in range(8)]
beats, roster = og._shift_beats(c, w, 8, "clerk")
assert [b["text"] for b in beats][:2] == ["LLM hour 0", "LLM hour 1"] and roster[0]["name"] == "Ann"
assert "_shift_story" not in c

# a longer shift than planned: the extra hours are plain
og.request_shift_story(c, w, 4 * 60)
box[c["_shift_story"]["key"]] = [{"hour": i + 1, "text": f"LLM {i}"} for i in range(4)]
beats, _ = og._shift_beats(c, w, 6, "clerk")
assert len(beats) == 6 and beats[3]["text"] == "LLM 3" and beats[4]["text"].startswith("Continued working"), beats

# not back yet (or lost in a restart): the plain story, no waiting
og.request_shift_story(c, w, 8 * 60)
beats, _ = og._shift_beats(c, w, 8, "clerk")
assert len(beats) == 8 and all("clerk" in b["text"] for b in beats)

# never asked (shift began before this change): plain too
beats, _ = og._shift_beats(person(), w, 3, "clerk")
assert len(beats) == 3
print("all passed")
