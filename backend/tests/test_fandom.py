"""Tastes, idols and inspirations; what's on TV (asked for, or theirs; one channel per TV; not for kids); music others
hear; favourites from what they keep coming back to."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from systems import fandom as F


def world():
    return {"tick": 1000, "characters": {}, "props": [{"id": "tv1", "template": "television", "building_id": "h"},
                                                      {"id": "st1", "template": "surround_sound", "building_id": "h"}],
            "definitions": {"sports_teams": {"nfl_buffalo_bills": {"name": "Buffalo Bills"}}}}


def char(cid, age, **kw):
    c = {"id": cid, "name": f"{cid.title()} Carter", "age": age, "building_id": "h", "room_id": "h:living",
         "traits": [], "relationships": {}}
    c.update(kw)
    return c


w = world()
dad = char("dad", 40, traits=["patient", "honest", "humble"], supported_teams={"football": "nfl_buffalo_bills"},
           hobbies=["football"])
kid = char("kid", 7)
teen = char("teen", 15, traits=["rebellious", "creative"])
w["characters"] = {"dad": dad, "kid": kid, "teen": teen}
f = F.ensure(dad, w)
assert f["tv"]["genres"] and f["music"]["genres"] and f["sports"]["teams"]["football"] == "nfl_buffalo_bills"
assert f["inspirations"] and f["inspirations"][0]["id"] == "lincoln", f["inspirations"]
assert not F.ensure(kid, w)["inspirations"] and not set(F.ensure(kid, w)["tv"]["genres"]) & {"crime", "horror", "soap", "news"}
assert F.ensure(dad, w) is f                              # seeded once
line = F.prompt_line(dad, w)
assert "Abraham Lincoln" in line and "Buffalo Bills" in line, line
print("tastes ok")

# what's on
random.seed(3)
assert F.pick_show(dad, w, "Precinct 9")["title"] == "Precinct 9"
assert F.pick_show(dad, w, "the kids' show")["genre"] == "kids"
assert F.pick_show(dad, w, "something funny")["genre"] == "comedy"
s = F.pick_show(kid, w, "a horror show")
assert s["genre"] in ("cartoons", "kids") and "not allowed" in kid["cognition"]["staged_knowledge"][-1]
sp = F.pick_show(dad, w, "the football game")
assert sp["genre"] == "sports" and "no game" in sp["about"]
print("pick ok")

# one channel per TV: the kid joins what dad has on
dad["activity"] = {"type": "watch_tv", "target_id": "tv1", "phase": "using", "program_request": "Precinct 9"}
F.begin(dad, w, dad["activity"])
assert dad["activity"]["program"]["title"] == "Precinct 9"
kid["activity"] = {"type": "watch_tv", "target_id": "tv1", "phase": "using", "program_request": "Pup Patrol"}
F.begin(kid, w, kid["activity"])
assert kid["activity"]["program"]["title"] == "Precinct 9" and "already watching" in kid["cognition"]["staged_knowledge"][-1]
assert any(e.get("what") == "watching Precinct 9" for e in dad["screen_log"])
assert next(p for p in w["props"] if p["id"] == "tv1")["current_speech"] == "📺 Precinct 9"
print("channel ok")

# music: the room hears it; liked lifts, disliked grates
tf = F.ensure(teen, w)
dad["activity"] = {"type": "listen_to_music", "target_id": "st1", "phase": "using", "music_request": tf["music"]["dislikes"][0] if False else "jazz"}
teen["fandom"]["music"]["dislikes"] = ["jazz"]
F.begin(dad, w, dad["activity"])
assert dad["activity"]["music"]["genre"] == "jazz"
assert "can't stand it" in teen["cognition"]["staged_knowledge"][-1]
print("music ok")

# the third time, a favourite
for _ in range(3):
    dad["_last_program"] = {"id": "hidden_history", "title": "Hidden History", "genre": "documentary"}
    F.on_finished({"character_id": "dad", "activity_type": "watch_tv"}, w)
assert "hidden_history" in dad["fandom"]["tv"]["shows"]
d = F.describe(dad, w)
assert d["inspirations"][0]["name"] == "Abraham Lincoln" and any(s["title"] == "Hidden History" for s in d["tv"]["shows"])
print("all passed")
