"""Consoles and games (alone, together, controllers, the TV, ratings, results) and trends (50 kept, weekly churn,
heard from TV / social media / people by interest, likelier to be brought up the more it's heard)."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from systems import video_games as VG
from systems import trends as TR
from systems import fandom as F


def world():
    return {"tick": 10000, "calendar": {"year": 2026, "month": 12, "day": 17, "minute_of_day": 1000, "weekday": "thursday"},
            "characters": {}, "props": [], "definitions": {"prop_templates": {"television": {"tags": ["tv", "screen"]}, "gaming_console": {"tags": ["gaming"]}}}}


w = world()
con = {"id": "con1", "template": "gaming_console", "building_id": "h", "room_id": "h:living", "x": 5, "y": 5,
       "console": {"model": "nova_station", "name": "Nova Station 5", "max_players": 4, "controllers": 2}}
tv = {"id": "tv1", "template": "television", "building_id": "h", "room_id": "h:living", "x": 5, "y": 4}
w["props"] = [con, tv]
kid = {"id": "kid", "name": "Chris Carter", "age": 9, "building_id": "h", "x": 4, "y": 6, "traits": []}
alex = {"id": "alex", "name": "Alex Carter", "age": 6, "building_id": "h", "x": 4, "y": 7, "traits": ["competitive"]}
dad = {"id": "dad", "name": "Anthony Carter", "age": 36, "building_id": "h", "x": 6, "y": 6, "traits": []}
w["characters"] = {"kid": kid, "alex": alex, "dad": dad}

# the seat-finding (action_router._route_watch_tv) stands in: they sit in front of the TV
import systems.action_router as AR
def fake_watch(c, world, action):
    c["activity"] = {"type": "watch_tv", "target_id": action.get("target"), "phase": "using", "duration": 2700}
AR._route_watch_tv = fake_watch

random.seed(2)
assert VG.start(kid, w, {"what": "Frontline Ops"})                  # an M game: too young
assert kid["activity"]["type"] == "play_video_game" and kid["activity"]["game"]["id"] != "frontline_ops"
assert "too young" in kid["cognition"]["staged_knowledge"][-2]
VG.sessions(w).clear(); kid["activity"] = None
assert VG.start(kid, w, {"what": "Turbo Kart Rally with Alex"})
s = VG.session_on(w, "con1")
assert s["game_id"] == "turbo_kart" and s["players"] == ["kid"]
assert "wants you to play Turbo Kart Rally" in alex["cognition"]["staged_knowledge"][-1]
assert "1 free controller" in VG.context_line(alex, w)
assert VG.start(alex, w, {})                                        # joins
assert s["players"] == ["kid", "alex"] and alex["activity"]["game"]["id"] == "turbo_kart"
assert not VG.start(dad, w, {})                                     # two controllers: full
assert "no free controller" in dad["cognition"]["staged_knowledge"][-1]
# dad sits down to watch: he watches them play
dad["activity"] = {"type": "watch_tv", "target_id": "tv1", "phase": "using"}
F.begin(dad, w, dad["activity"])
assert dad["activity"]["program"]["genre"] == "gaming" and "Turbo Kart" in dad["activity"]["program"]["title"]
# done: a winner
VG.on_finished({"character_id": "kid", "activity_type": "play_video_game"}, w, rng=random.Random(1))
st = VG.stats(kid)
assert st["played"] == 1 and st["wins"] + st["losses"] == 1 and s["players"] == ["alex"]
VG.on_finished({"character_id": "alex", "activity_type": "play_video_game"}, w, rng=random.Random(1))
assert VG.session_on(w, "con1") is None
print("games ok")

# the TV is taken: no game
VG.sessions(w).clear()
dad["activity"] = None
mom = {"id": "mom", "name": "Rebecca Carter", "age": 34, "building_id": "h", "x": 5, "y": 6, "traits": [],
       "activity": {"type": "watch_tv", "target_id": "tv1", "phase": "using", "program": {"title": "Precinct 9"}}}
w["characters"]["mom"] = mom
kid["activity"] = None
assert not VG.start(kid, w, {}) and "watching Precinct 9" in kid["cognition"]["staged_knowledge"][-1]
print("tv ok")

# trends: 50 kept; weekly churn
t = TR.trends(w)
assert len(t) == 50 and all({"tag", "category", "heat"} <= set(x) for x in t)
gone = TR.refresh(w, rng=random.Random(4))
assert len(w["trends"]) == 50 and len(gone) == TR.CHURN and not set(gone) & {x["tag"] for x in w["trends"]}
# by interest: a gamer mostly hears gaming trends
gamer = {"id": "g", "name": "Gamer Guy", "age": 20, "fandom": {"games": {"genres": ["racing"]}, "tv": {"genres": []}},
         "hobbies": []}
cats = [TR.pick_for(gamer, w, random.Random(i))["category"] for i in range(300)]
share = cats.count("gaming") / len(cats)
base = sum(1 for x in w["trends"] if x["category"] == "gaming") / 50
assert share > base * 1.3, (share, base)
# heard on TV, said by someone: it counts; the more heard, the likelier brought up
tag = next(x for x in w["trends"])
for i in range(5):
    TR.expose(gamer, w, "tv", trend=tag)
assert gamer["trend_exposure"][tag["tag"]]["n"] == 5 and TR.mention_chance(5) > TR.mention_chance(1)
assert tag["tag"] in TR.prompt_line(gamer, w)
listener = {"id": "l", "name": "Lis", "age": 30}
w["characters"].update({"g": gamer, "l": listener})
TR.on_speech({"character_id": "g", "target_id": "l", "utterance": f"Have you seen all this {tag['tag']} stuff?"}, w)
assert listener["trend_exposure"][tag["tag"]]["n"] == 1
hits = sum(1 for i in range(200) if TR.topic_subject(gamer, {"id": f"o{i}"}, w))
assert hits > 100, hits
print("all passed")
