"""
systems/video_games.py -- game consoles: playing alone or together, on a TV (the user, 2026-12-17).

  consoles   a "gaming_console" prop next to a TV (homes with children or a gamer get one, once: ensure_consoles), with
             prop["console"] = {"model", "name", "max_players" (2 or 4), "controllers"}. Any game runs on any console.
  playing    play_video_game | the console | what -- a game by title or kind ("racing", "something we can all play"), and
             "with <name>" to ask someone along. It needs the console's TV: someone watching it has to finish first.
             A session (world["game_sessions"]) holds who's playing what; others join (play_video_game on the same
             console) while there's a free controller and the game takes that many. Ratings: T 13+, M 17+.
  results    a game played against someone ends with a winner (c["game_stats"]["level"], and luck): a little better at
             it for playing, a memory of the win or the loss, and between the players a bit of fun -- or, for a sore
             loser, a sting.
  watching   a TV with a game on shows "🎮 <title>"; someone who sits down to watch it watches them play
             (systems/fandom.py).
"""

import random
import re
import uuid

from data.fandom_catalog import CONSOLES, GAMES, GAME_GENRES, RATING_AGE

GAME = {g[0]: {"id": g[0], "title": g[1], "genre": g[2], "max_players": g[3], "rating": g[4], "about": g[5]} for g in GAMES}
CONSOLE = {c[0]: {"id": c[0], "name": c[1], "max_players": c[2], "controllers": c[3]} for c in CONSOLES}
COMPETITIVE = {"racing", "shooter", "sports", "party", "fighting", "puzzle", "strategy", "dance"}
SESSION_MINUTES = 45


def _chars(world):
    return world.get("characters") or {}


def _first(c):
    return str((c or {}).get("name") or "someone").split(" ")[0]


def _tell(c, line):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)


def _age(c):
    try:
        return float(c.get("age") or 30)
    except (TypeError, ValueError):
        return 30.0


def stats(c):
    s = c.get("game_stats")
    if not s:
        rng = random.Random(f"gamer:{c.get('id')}")
        lvl = rng.random() * 0.5 + (0.25 if 10 <= _age(c) <= 30 else 0)
        s = c["game_stats"] = {"level": round(min(0.95, lvl), 2), "played": 0, "wins": 0, "losses": 0, "by_game": {}}
    return s


# ── consoles ─────────────────────────────────────────────────────────────────────────────────────────────────────

def console_info(prop):
    if prop.get("console"):
        return prop["console"]
    rng = random.Random(f"console:{prop.get('id')}")
    m = rng.choice(list(CONSOLE.values()))
    prop["console"] = {"model": m["id"], "name": m["name"], "max_players": m["max_players"],
                       "controllers": m["controllers"] + (2 if m["max_players"] == 4 and rng.random() < 0.5 else 0)}
    return prop["console"]


def _is_console(world, p):
    return p.get("template") == "gaming_console"


def _tv_for(world, console):
    from systems.props import get_prop_tags
    tvs = [p for p in world.get("props") or [] if p.get("building_id") == console.get("building_id")
           and "tv" in set(get_prop_tags(world, p))]
    same = [p for p in tvs if p.get("room_id") and p.get("room_id") == console.get("room_id")]
    pool = same or tvs
    if not pool:
        return None
    return min(pool, key=lambda p: abs(p.get("x", 0) - console.get("x", 0)) + abs(p.get("y", 0) - console.get("y", 0)))


def ensure_consoles(world):
    """Once at start: a console by the living-room TV in homes with children (6-17) or someone into video games."""
    from systems.home_stock import add_furniture
    chars = _chars(world)
    for hh in (world.get("households") or {}).values():
        homes = set(hh.get("building_ids") or []) | ({hh.get("home_id")} if hh.get("home_id") else set())
        if not homes or any(_is_console(world, p) and p.get("building_id") in homes for p in world.get("props") or []):
            continue
        members = [chars[m] for m in hh.get("members") or [] if m in chars]
        hobbies = " ".join(str(h.get("name") if isinstance(h, dict) else h) for m in members for h in m.get("hobbies") or [])
        if not (any(6 <= _age(m) < 18 for m in members) or re.search(r"video|game|esport", hobbies, re.I)):
            continue
        from systems.props import get_prop_tags
        tv = next((p for p in world.get("props") or [] if p.get("building_id") in homes and "tv" in set(get_prop_tags(world, p))
                   and "living" in str(p.get("room_id") or "")), None) or \
            next((p for p in world.get("props") or [] if p.get("building_id") in homes and "tv" in set(get_prop_tags(world, p))), None)
        if not tv or not tv.get("room_id"):
            continue
        p = add_furniture(world, hh, "gaming_console", (tv["room_id"],))
        if p:
            p["added_by"] = "video_games"
            console_info(p)
            try:
                from sim_loop import _mark_dirty
                _mark_dirty(world, prop_ids={p["id"]})
            except Exception:                             # noqa: BLE001
                pass


def _find_console(c, world, target=None):
    from systems.props import get_prop_by_id
    p = get_prop_by_id(world, target) if target else None
    if p and _is_console(world, p):
        return p
    mine = [p for p in world.get("props") or [] if _is_console(world, p) and p.get("building_id") == c.get("building_id")]
    if not mine:
        return None
    return min(mine, key=lambda p: abs(p.get("x", 0) - c.get("x", 0)) + abs(p.get("y", 0) - c.get("y", 0)))


# ── sessions ─────────────────────────────────────────────────────────────────────────────────────────────────────

def sessions(world):
    return world.setdefault("game_sessions", {})


def session_on(world, console_id):
    for sid, s in sessions(world).items():
        if s.get("console_id") == console_id and s.get("players"):
            return s
    return None


def room_for(world, s):
    con = next((p for p in world.get("props") or [] if p.get("id") == s.get("console_id")), {})
    info = console_info(con) if con else {"max_players": 2, "controllers": 2}
    game = GAME.get(s.get("game_id")) or {"max_players": 1}
    return min(info["max_players"], info["controllers"], game["max_players"])


def pick_game(c, world, words=None, players=1, rng=random):
    low = str(words or "").lower()
    age = _age(c)
    ok = [g for g in GAME.values() if age >= RATING_AGE[g["rating"]]]
    for g in GAME.values():
        if g["title"].lower() in low or g["id"].replace("_", " ") in low:
            if age < RATING_AGE[g["rating"]]:
                alt = rng.choice([x for x in ok if x["genre"] == g["genre"]] or ok)
                _tell(c, f"You're too young for {g['title']} -- you play {alt['title']} instead.")
                return alt
            return g
    genre = next((gg for gg in GAME_GENRES if gg in low), None)
    if re.search(r"all|together|everyone|family|party", low):
        players = max(players, 3)
    fav = ((c.get("fandom") or {}).get("games") or {})
    pool = [g for g in ok if (not genre or g["genre"] == genre) and g["max_players"] >= players]
    favs = [g for g in pool if g["id"] in (fav.get("titles") or []) or g["genre"] in (fav.get("genres") or [])]
    pool = favs or pool or ok
    return rng.choice(pool)


def start(c, world, action):
    """play_video_game: join a game going on at the console, or start one."""
    words = action.get("what") or action.get("detail") or action.get("about") or ""
    con = _find_console(c, world, action.get("target") or action.get("target_id"))
    if not con:
        _tell(c, "There's no games console here.")
        return False
    info = console_info(con)
    tv = _tv_for(world, con)
    if not tv:
        _tell(c, f"The {info['name']} isn't hooked up to a TV.")
        return False
    s = session_on(world, con["id"])
    if s:
        if c["id"] in s["players"]:
            return False
        if len(s["players"]) >= room_for(world, s):
            game = GAME.get(s["game_id"], {})
            _tell(c, f"{', '.join(_first(_chars(world).get(p)) for p in s['players'])} "
                     f"{'is' if len(s['players']) == 1 else 'are'} playing {game.get('title', 'a game')} -- "
                     f"no free controller (or it's single-player).")
            return False
        game = GAME[s["game_id"]]
    else:
        watching = [o for o in _chars(world).values() if o is not c and (o.get("activity") or {}).get("type") == "watch_tv"
                    and (o.get("activity") or {}).get("target_id") == tv["id"]]
        if watching:
            prog = ((watching[0].get("activity") or {}).get("program") or {}).get("title") or "something"
            _tell(c, f"{_first(watching[0])} is watching {prog} on that TV.")
            return False
        game = pick_game(c, world, words)
        s = {"id": f"gs_{uuid.uuid4().hex[:8]}", "console_id": con["id"], "tv_id": tv["id"], "game_id": game["id"],
             "players": [], "ever": [], "started_tick": world.get("tick", 0)}
        sessions(world)[s["id"]] = s
    from systems.action_router import _route_watch_tv
    before = c.get("activity")
    _route_watch_tv(c, world, {"target": tv["id"], "_for_game": True})
    act = c.get("activity")
    if not act or act is before or act.get("type") != "watch_tv":
        if not s["players"]:
            sessions(world).pop(s["id"], None)
        _tell(c, "There's nowhere to sit where you can see that TV.")
        return False
    act["type"] = "play_video_game"
    act["game_session"] = s["id"]
    act["game"] = {"id": game["id"], "title": game["title"], "genre": game["genre"]}
    act["duration"] = SESSION_MINUTES * 60
    act.pop("program", None)
    s["players"].append(c["id"])
    if c["id"] not in s["ever"]:
        s["ever"].append(c["id"])
    from systems.fandom import _bubble
    _bubble(world, tv, f"🎮 {game['title']}", 20)
    who = [_first(_chars(world).get(p)) for p in s["players"] if p != c["id"]]
    _tell(c, f"You're playing {game['title']} on the {info['name']}" + (f" with {', '.join(who)}." if who else "."))
    _invite(c, world, s, game, words)
    _note_fandom(c, world, game)
    return True


def _invite(c, world, s, game, words):
    m = re.search(r"\bwith\s+(.+)$", str(words or ""), re.I)
    if not m:
        return
    from systems.conditional_demands import _person_named
    who = _person_named(world, m.group(1), exclude={c["id"]})
    if not who or who.get("building_id") != c.get("building_id") or who.get("off_grid"):
        return
    _tell(who, f"{_first(c)} wants you to play {game['title']} with them (play_video_game to join).")
    try:
        from brain.cognition_scheduler import wake_character
        wake_character(who, world, "invited_to_play", {"line": f"{_first(c)} asks you to play {game['title']}."})
    except Exception:                                     # noqa: BLE001
        pass


def _note_fandom(c, world, game):
    try:
        from systems.fandom import ensure, _note
        f = ensure(c, world)
        g = f.setdefault("games", {"genres": [], "titles": []})
        k = f"game:{game['id']}"
        f["counts"][k] = f["counts"].get(k, 0) + 1
        if f["counts"][k] >= 3 and game["id"] not in g["titles"]:
            g["titles"].append(game["id"])
        _note(c, world, "game", game["title"], game["genre"])
    except Exception:                                     # noqa: BLE001
        pass


def on_finished(data, world, rng=random):
    """A player stops: the result, if they played someone."""
    if (data or {}).get("activity_type") != "play_video_game":
        return
    c = _chars(world).get((data or {}).get("character_id"))
    if not c:
        return
    for sid, s in list(sessions(world).items()):
        if c["id"] not in s.get("players", []):
            continue
        s["players"].remove(c["id"])
        game = GAME.get(s["game_id"]) or {}
        st = stats(c)
        st["played"] += 1
        st["level"] = round(min(0.98, st["level"] + 0.004), 3)
        rivals = [_chars(world).get(p) for p in s.get("ever", []) if p != c["id"] and _chars(world).get(p)]
        if rivals and game.get("genre") in COMPETITIVE:
            _result(c, rivals, game, world, rng)
        if not s["players"]:
            sessions(world).pop(sid, None)
        break


def _result(c, rivals, game, world, rng):
    from brain.memory import store_memory
    from brain.emotion import nudge
    best = max(rivals, key=lambda r: stats(r)["level"])
    p_win = 0.5 + (stats(c)["level"] - stats(best)["level"]) * 0.6
    won = rng.random() < max(0.1, min(0.9, p_win))
    names = ", ".join(_first(r) for r in rivals)
    st = stats(c)
    if won:
        st["wins"] += 1
        nudge(c, 3, f"beat {names} at {game['title']}", world)
        store_memory(c, f"I beat {names} at {game['title']}.", importance=0.3, tags=["games", "win"],
                     tick=world.get("tick", 0), source="internal")
    else:
        st["losses"] += 1
        sore = {"competitive", "sore_loser", "hot_tempered", "impatient", "arrogant"} & {
            str(t).lower() for t in (c.get("traits") or []) + (c.get("personality_traits") or [])}
        nudge(c, -2 if sore else 0, f"lost to {names} at {game['title']}", world)
        store_memory(c, f"{names} beat me at {game['title']}" + (" -- I hate losing." if sore else "."),
                     importance=0.3, tags=["games", "loss"], tick=world.get("tick", 0), source="internal")
    by = st["by_game"].setdefault(game["id"], {"wins": 0, "losses": 0})
    by["wins" if won else "losses"] += 1
    try:
        from brain.relationships import ensure_relationship
        for r in rivals:
            rel = ensure_relationship(c, r["id"])
            rel["friendship"] = min(100, (rel.get("friendship") or 0) + 0.5)
    except Exception:                                     # noqa: BLE001
        pass


def context_line(c, world):
    """For their turn: a game going on in the house they could join."""
    out = []
    for s in sessions(world).values():
        con = next((p for p in world.get("props") or [] if p.get("id") == s.get("console_id")), None)
        if not con or con.get("building_id") != c.get("building_id") or c["id"] in s.get("players", []):
            continue
        game = GAME.get(s["game_id"]) or {}
        free = room_for(world, s) - len(s["players"])
        who = ", ".join(_first(_chars(world).get(p)) for p in s["players"])
        out.append(f"{who} {'is' if len(s['players']) == 1 else 'are'} playing {game.get('title')} on the console"
                   + (f" ({free} free controller{'s' if free > 1 else ''} -- play_video_game to join)." if free > 0 else "."))
    return " ".join(out) or None


def sweep(world, entry=None):
    """Sessions whose players have all gone (a crash, an interrupt) are cleared."""
    chars = _chars(world)
    for sid, s in list(sessions(world).items()):
        s["players"] = [p for p in s.get("players", []) if (chars.get(p) or {}).get("activity", {}) and
                        ((chars.get(p) or {}).get("activity") or {}).get("game_session") == sid]
        if not s["players"]:
            sessions(world).pop(sid, None)


from core import scheduler as _scheduler            # noqa: E402
from core.event_bus import subscribe as _subscribe  # noqa: E402

_scheduler.register_recurring("video_games", sweep, 120, offset=41)
_subscribe("activity_finished", on_finished)
