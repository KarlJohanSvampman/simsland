"""
systems/fandom.py -- what someone likes on TV and in music, who and what they're a fan of, and who they look up to (the
user, 2026-12-17).

c["fandom"] = {
    "tv":      {"genres": [...], "shows": [show ids], "dislikes": [genre]},
    "music":   {"genres": [...], "artists": [artist ids], "dislikes": [genre]},
    "sports":  {"teams": {sport: team id}, "watches": bool},       (teams: the ones they support, systems/sports.py)
    "idols":   [celebrity ids],                                   (from their crushes of kind "idol", systems/crushes.py)
    "inspirations": [{"id", "why"}],                               (real people from history, data/fandom_catalog.py)
    "counts":  {"show:<id>" | "artist:<id>": n},                   (what they keep coming back to becomes a favourite)
    "recent":  [{"kind": "tv" | "music", "what", "genre", "tick"}],
}
Seeded once per character (by age, sex, traits, hobbies -- the same every time for the same character).

watch_tv | the TV | what -- "the kids' show", "Precinct 9", "the football game", "something funny": a show (or the live
  game, when one's on, for a team they follow -- systems/sports_broadcast.py narrates it). Nothing named: something from
  their favourite genres. Someone already watching that TV: they watch what's on. Too old for a child: a kids' show.
listen_to_music | the stereo | what -- an artist or a genre; nothing named, one of theirs. Others in the room hear it:
  a genre they like lifts them, one they can't stand grates.
A good watch or listen lifts the mood (more for a favourite); the third time with the same show or artist, it's one of
their favourites. What they watched goes in the screen log (conversation topics pick it up).

Their turn says, briefly, what they like -- and who they look up to and what that person stood for, which is how the
model is asked to let it colour their thinking.
"""

import random
import re
import zlib

from data.fandom_catalog import (TV_SHOWS, TV_GENRES, ADULT_GENRES, MUSIC_GENRES, ARTISTS, INSPIRATIONS,
                                 MOVIES, MOVIE_GENRES)

VERSION = 2
FAVOURITE_AFTER = 3
RECENT_KEPT = 20
SHOWS = {s[0]: {"id": s[0], "title": s[1], "genre": s[2], "ages": s[3], "about": s[4]} for s in TV_SHOWS}
MOVIE = {m[0]: {"id": m[0], "title": m[1], "genre": m[2], "runtime": m[3], "kind": "movie"} for m in MOVIES}
ARTIST = {a[0]: {"id": a[0], "name": a[1], "genre": a[2], "ages": a[3]} for a in ARTISTS}
INSP = {i[0]: {"id": i[0], "name": i[1], "field": i[2], "years": i[3], "values": i[4], "fits": i[5], "outlook": i[6]}
        for i in INSPIRATIONS}
_GENRE_WORDS = {
    "kids": r"kids?'? ?(show|tv|programme|program)|children'?s|toddler|pup patrol|bloop",
    "cartoons": r"cartoons?|animated", "sports": r"\b(game|match|football|soccer|basketball|hockey|baseball|sports?)\b",
    "news": r"\bnews\b", "drama": r"\bdrama\b", "comedy": r"\b(comedy|funny|sitcom|laugh)", "reality": r"\breality\b",
    "documentary": r"documentar", "cooking": r"\b(cooking|chef|baking)", "crime": r"\b(crime|detective|cop|police)",
    "sci_fi": r"sci-?fi|space|science fiction", "soap": r"\bsoap", "game_show": r"game show|quiz",
    "talk_show": r"talk show|late show", "anime": r"\banime\b", "horror": r"\b(horror|scary)",
    "romance": r"\b(romance|romantic|love story)", "nature": r"\b(nature|animals?|wildlife)",
}
_MUSIC_WORDS = {
    "pop": r"\bpop\b", "rock": r"\brock\b", "hip_hop": r"hip ?hop|\brap\b", "country": r"\bcountry\b", "jazz": r"\bjazz",
    "classical": r"classical|symphon|orchestra|piano music", "electronic": r"electronic|edm|techno|house music|dance music",
    "metal": r"\bmetal\b", "rnb": r"r ?(&|n|and) ?b|\brnb\b", "folk": r"\bfolk\b", "indie": r"\bindie\b",
    "reggae": r"reggae", "latin": r"\blatin|salsa|reggaeton", "blues": r"\bblues\b", "punk": r"\bpunk\b",
    "kpop": r"k-?pop", "soul": r"\bsoul\b", "gospel": r"gospel|hymn", "kids_songs": r"kids'? songs|nursery|children'?s songs",
}


def _rng(c, salt):
    return random.Random(zlib.crc32(f"fandom:{salt}:{c.get('id')}".encode()))


def _age(c):
    try:
        return float(c.get("age") or 30)
    except (TypeError, ValueError):
        return 30.0


def _traits(c):
    return {str(t).lower() for t in list(c.get("traits") or []) + list(c.get("personality_traits") or [])
            + list(c.get("physical_traits") or [])}


def _for_age(ages, age, slack=4):
    lo, hi = ages
    return lo - slack <= age <= hi + slack


def _tv_genres_for(c):
    age = _age(c)
    if age < 6:
        return ["kids", "cartoons"]
    if age < 10:
        return ["cartoons", "kids", "nature", "comedy", "game_show"]
    if age < 13:
        return ["cartoons", "anime", "comedy", "sci_fi", "game_show", "nature", "sports"]
    if age < 20:
        return ["anime", "reality", "comedy", "sci_fi", "horror", "romance", "sports", "drama", "esports"]
    if age < 60:
        return ["drama", "comedy", "crime", "reality", "sports", "cooking", "documentary", "sci_fi", "news", "soap",
                "romance", "talk_show", "horror"]
    return ["news", "documentary", "soap", "game_show", "cooking", "nature", "drama", "talk_show", "crime"]


def _music_genres_for(c):
    age = _age(c)
    if age < 8:
        return ["kids_songs", "pop"]
    if age < 13:
        return ["pop", "kpop", "hip_hop", "kids_songs"]
    if age < 25:
        return ["pop", "hip_hop", "electronic", "rnb", "indie", "kpop", "rock", "latin", "punk", "metal"]
    if age < 50:
        return ["rock", "pop", "hip_hop", "country", "rnb", "indie", "electronic", "latin", "reggae", "metal", "soul", "folk"]
    return ["country", "rock", "jazz", "classical", "soul", "blues", "folk", "gospel"]


def ensure(c, world=None):
    f = c.get("fandom")
    if f and f.get("version") == VERSION:
        return f
    age = _age(c)
    tr = _traits(c)
    hobbies = " ".join(str(h.get("name") if isinstance(h, dict) else h) for h in (c.get("hobbies") or [])).lower()
    r = _rng(c, "tv")
    pool = _tv_genres_for(c)
    if re.search(r"sport|football|soccer|basket|hockey|baseball|fitness", hobbies) and "sports" not in pool:
        pool.insert(0, "sports")
    if re.search(r"cook|bak", hobbies):
        pool.insert(0, "cooking")
    genres = []
    for g in pool:
        if len(genres) >= 3:
            break
        if r.random() < 0.45 or (len(genres) < 2 and pool.index(g) >= len(pool) - 2):
            genres.append(g)
    genres = genres or pool[:2]
    shows = [s["id"] for s in SHOWS.values() if s["genre"] in genres and _for_age(s["ages"], age)]
    r.shuffle(shows)
    tv_dis = [g for g in TV_GENRES if g not in genres and ADULT_GENRES.get(g, 0) <= age and g not in ("kids", "cartoons")]
    r2 = _rng(c, "music")
    mpool = _music_genres_for(c)
    if re.search(r"music|guitar|piano|sing|band", hobbies):
        mpool = mpool + ["rock", "jazz", "classical"]
    mg = list(dict.fromkeys(r2.sample(mpool, min(len(mpool), 2 + (r2.random() < 0.4)))))
    artists = [a["id"] for a in ARTIST.values() if a["genre"] in mg and _for_age(a["ages"], age, 8)]
    r2.shuffle(artists)
    m_dis = [g for g in MUSIC_GENRES if g not in mg and g != "kids_songs"]
    teams = dict(c.get("supported_teams") or {})
    idols = [x.get("target_id") for x in (c.get("crushes") or []) if isinstance(x, dict) and x.get("attraction_type") == "idol"]
    f = {"version": VERSION,
         "tv": {"genres": genres, "shows": shows[:2], "dislikes": r.sample(tv_dis, 1) if tv_dis and age >= 10 else []},
         "music": {"genres": mg, "artists": artists[:2], "dislikes": r2.sample(m_dis, 1) if m_dis and age >= 10 else []},
         "sports": {"teams": teams, "watches": bool(teams) or "sports" in genres},
         "idols": [i for i in idols if i],
         "games": _seed_games(c, r),
         "esports": _seed_esports(c, r, hobbies),
         "inspirations": pick_inspirations(c),
         "counts": (f or {}).get("counts") or {}, "recent": (f or {}).get("recent") or []}
    c["fandom"] = f
    return f


def _seed_games(c, r):
    from data.fandom_catalog import GAMES, GAME_GENRES, RATING_AGE
    age = _age(c)
    hob = " ".join(str(h.get("name") if isinstance(h, dict) else h) for h in (c.get("hobbies") or [])).lower()
    keen = 6 <= age < 30 or "video" in hob or "esport" in hob
    if not keen and r.random() < 0.6:
        return {"genres": [], "titles": []}
    ok = [g for g in GAMES if age >= RATING_AGE[g[4]]]
    gen = r.sample(sorted({g[2] for g in ok}), min(2, len({g[2] for g in ok}))) if ok else []
    titles = [g[0] for g in ok if g[2] in gen]
    r.shuffle(titles)
    return {"genres": gen, "titles": titles[:2]}


def _seed_esports(c, r, hobbies):
    from data.fandom_catalog import ESPORTS_TEAMS
    if not ("esport" in hobbies or (10 <= _age(c) < 35 and r.random() < 0.25)):
        return {"teams": []}
    return {"teams": [r.choice(ESPORTS_TEAMS)[0]]}


def pick_inspirations(c):
    """Who from history they look up to: the figures whose outlook best fits their traits (one, sometimes two). Children
    under 10 don't have one yet."""
    if _age(c) < 10:
        return []
    tr = _traits(c)
    r = _rng(c, "insp")
    scored = []
    for i in INSP.values():
        s = len(set(i["fits"]) & tr) * 2 + r.random()
        if "career_ambitious" in tr and i["field"] == "business":
            s += 0.8
        if _age(c) < 18 and i["field"] in ("sports", "arts", "exploration"):
            s += 0.6
        scored.append((s, i))
    scored.sort(key=lambda x: -x[0])
    top = [i for s, i in scored[:5]]
    first = top[0] if scored[0][0] >= 2 else r.choice(top)
    out = [{"id": first["id"], "why": ", ".join(sorted(set(first["fits"]) & tr)) or "what they stood for"}]
    if r.random() < 0.35:
        second = next((i for i in top if i["id"] != first["id"] and i["field"] != first["field"]), None)
        if second:
            out.append({"id": second["id"], "why": ", ".join(sorted(set(second["fits"]) & tr)) or "what they stood for"})
    return out


# ── choosing what's on ───────────────────────────────────────────────────────────────────────────────────────────

def _live_game(c, world):
    """A game on right now for a team they follow: (sport, scope, fixture) or None."""
    try:
        from systems.sports_leagues import GAME_DURATION_TICKS
    except Exception:                                     # noqa: BLE001
        return None
    tick = world.get("tick", 0)
    teams = set((c.get("supported_teams") or {}).values()) | set((c.get("local_team") or {}).values()
                                                                    if isinstance(c.get("local_team"), dict) else [])
    for sport, by_scope in (world.get("sports_leagues") or {}).items():
        for scope, league in (by_scope or {}).items():
            for fx in (league or {}).get("schedule") or []:
                st = fx.get("scheduled_tick") or 0
                if st <= tick < st + GAME_DURATION_TICKS and (not teams or teams & {fx.get("home"), fx.get("away"),
                                                                                     fx.get("home_id"), fx.get("away_id")}):
                    return sport, scope, fx
    return None


def pick_show(c, world, words=None, rng=random):
    """{"id", "title", "genre", "about"} (+ "game" for a live match) for what they asked for, or what they'd pick."""
    f = ensure(c, world)
    age = _age(c)
    low = str(words or "").lower()
    if low:
        for s in SHOWS.values():
            if s["title"].lower() in low or s["id"].replace("_", " ") in low:
                return _fit_age(dict(s), age, c)
        genre = next((g for g, rx in _GENRE_WORDS.items() if re.search(rx, low)), None)
    else:
        genre = None
    if genre == "sports" or (not low and "sports" in f["tv"]["genres"] and rng.random() < 0.3):
        live = _live_game(c, world)
        if live:
            sport, scope, fx = live
            return {"id": f"game_{fx.get('id')}", "title": f"the {sport} game", "genre": "sports",
                    "about": "live", "game": {"sport": sport, "scope": scope, "fixture_id": fx.get("id")}}
        if genre == "sports":
            return dict(SHOWS["sports_center_tonight"], about="highlights -- no game on right now")
    genres = [genre] if genre else f["tv"]["genres"]
    favs = [SHOWS[s] for s in f["tv"]["shows"] if s in SHOWS and SHOWS[s]["genre"] in genres]
    pool = favs or [s for s in SHOWS.values() if s["genre"] in genres and _for_age(s["ages"], age)] or \
        [s for s in SHOWS.values() if s["genre"] in genres]
    if not pool:
        pool = [s for s in SHOWS.values() if _for_age(s["ages"], age)]
    return _fit_age(dict(rng.choice(pool)), age, c)


def pick_movie(c, world, words=None, rng=random):
    """A movie to put on the TV: a top-listed title from a random genre (or the one they asked for). Each title carries
    its runtime in minutes, which the watch_movie route uses as the activity's duration (90-120 min if unknown)."""
    low = str(words or "").lower()
    if low:
        for m in MOVIE.values():
            if m["title"].lower() in low or m["id"].replace("_", " ") in low:
                return dict(m)
        genre = next((g for g in MOVIE_GENRES if g.replace("_", " ") in low or g in low), None)
    else:
        genre = None
    genre = genre or rng.choice(MOVIE_GENRES)
    pool = [m for m in MOVIE.values() if m["genre"] == genre]
    return dict(rng.choice(pool or list(MOVIE.values())))


def _fit_age(show, age, c):
    """A horror show for a nine-year-old: a kids' show instead (and they're told)."""
    if age < ADULT_GENRES.get(show["genre"], 0) or (age < 13 and show["ages"][0] >= 16):
        alt = dict(SHOWS["captain_cosmo"] if age >= 5 else SHOWS["pup_patrol"])
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"You're not allowed to watch {show['title']} -- you put on {alt['title']} instead.")
        return alt
    return show


def pick_music(c, world, words=None, rng=random):
    f = ensure(c, world)
    low = str(words or "").lower()
    if low:
        for a in ARTIST.values():
            if a["name"].lower() in low:
                return dict(a)
        genre = next((g for g, rx in _MUSIC_WORDS.items() if re.search(rx, low)), None)
        if genre:
            pool = [a for a in ARTIST.values() if a["genre"] == genre]
            return dict(rng.choice(pool)) if pool else {"id": genre, "name": f"some {genre.replace('_', ' ')}", "genre": genre}
    favs = [ARTIST[a] for a in f["music"]["artists"] if a in ARTIST]
    pool = favs or [a for a in ARTIST.values() if a["genre"] in f["music"]["genres"]]
    return dict(rng.choice(pool)) if pool else dict(rng.choice(list(ARTIST.values())))


# ── while it's on ────────────────────────────────────────────────────────────────────────────────────────────────

def _prop(world, pid):
    from systems.props import get_prop_by_id
    return get_prop_by_id(world, pid)


def _bubble(world, prop, text, secs=15):
    if not prop:
        return
    prop["current_speech"] = text
    prop["speech_until_tick"] = world.get("tick", 0) + secs
    try:
        from sim_loop import _mark_dirty
        _mark_dirty(world, prop_ids={prop["id"]})
    except Exception:                                     # noqa: BLE001
        pass


def _already_on(world, c, tv_id):
    for o in (world.get("characters") or {}).values():
        if o is c:
            continue
        a = o.get("activity") or {}
        if a.get("type") == "play_video_game" and a.get("target_id") == tv_id and a.get("game"):
            return ({"id": f"gaming_{a['game']['id']}", "title": f"{str(o.get('name') or '').split(' ')[0]} playing "
                                                               f"{a['game']['title']}", "genre": "gaming"}, o)
        if a.get("type") in ("watch_tv", "watch_movie") and a.get("target_id") == tv_id and a.get("program") and a.get("phase") != "walking":
            return a["program"], o
    return None, None


def on_started(data, world):
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    if c and c.get("activity"):
        begin(c, world, c["activity"])


def begin(c, world, act):
    """What's on: called when watching / listening starts (the action routes, and activity_started)."""
    t = act.get("type")
    if t == "watch_movie" and not act.get("program"):
        # A movie already on that TV: sit down and watch it with them. Otherwise play the one picked at routing time
        # (a title from a top list in a random genre), whose runtime set this activity's duration.
        on, who = _already_on(world, c, act.get("target_id"))
        if on:
            act["program"] = dict(on)
            if on.get("kind") == "movie":
                act["movie"] = dict(on)
                if on.get("runtime"):
                    act["duration"] = int(on["runtime"]) * 60
        else:
            act["program"] = dict(act.get("movie") or pick_movie(c, world, act.get("program_request")))
            act["movie"] = dict(act["program"])
        _bubble(world, _prop(world, act.get("target_id")), f"Now playing: {act['program']['title']}")
        _note(c, world, "tv", act["program"]["title"], act["program"]["genre"])
        c["_last_program"] = dict(act["program"])
    elif t in ("watch_tv", "watch_movie_together") and not act.get("program"):
        on, who = _already_on(world, c, act.get("target_id"))
        if on:
            act["program"] = dict(on)
            if act.get("program_request") and on.get("title", "").lower() not in str(act["program_request"]).lower():
                c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
                    f"{str(who.get('name') or '').split(' ')[0]} is already watching {on['title']} on that TV.")
        elif act.get("watching_game"):
            act["program"] = {"id": "game", "title": f"the {act['watching_game'].get('sport', '')} game",
                              "genre": "sports", "about": "live"}
        else:
            act["program"] = pick_show(c, world, act.get("program_request"))
            if act["program"].get("game"):
                act["watching_game"] = act["program"]["game"]
        _bubble(world, _prop(world, act.get("target_id")), f"📺 {act['program']['title']}")
        _note(c, world, "tv", act["program"]["title"], act["program"]["genre"])
        c["_last_program"] = dict(act["program"])
    elif t == "listen_to_music" and not act.get("music"):
        act["music"] = pick_music(c, world, act.get("music_request"))
        prop = _prop(world, act.get("target_id"))
        _bubble(world, prop, f"♪ {act['music']['name']}", 20)
        _note(c, world, "music", act["music"]["name"], act["music"]["genre"])
        _others_hear(c, world, act["music"])
        c["_last_music"] = dict(act["music"])


def _others_hear(c, world, music):
    """Whoever's in the room hears it: their own taste decides how it lands."""
    from brain.emotion import nudge
    first = str(c.get("name") or "someone").split(" ")[0]
    for o in (world.get("characters") or {}).values():
        if o is c or o.get("off_grid") or o.get("building_id") != c.get("building_id") or \
                o.get("room_id") != c.get("room_id") or ((o.get("activity") or {}).get("type") in ("sleep", "nap")):
            continue
        f = ensure(o, world)
        g = music.get("genre")
        if g in f["music"]["genres"] or music.get("id") in f["music"]["artists"]:
            nudge(o, 2, f"{first} put on {music['name']}", world)
            line = f"{first} put on {music['name']} -- you like this."
        elif g in f["music"]["dislikes"]:
            nudge(o, -2, f"{first}'s {g.replace('_', ' ')} music", world)
            line = f"{first} put on {music['name']} ({g.replace('_', ' ')}) -- you can't stand it."
        else:
            line = f"{first} put on some music ({music['name']})."
        o.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)


def _note(c, world, kind, what, genre):
    f = ensure(c, world)
    f.setdefault("recent", []).append({"kind": kind, "what": what, "genre": genre, "tick": world.get("tick", 0)})
    del f["recent"][:-RECENT_KEPT]
    if kind == "tv":
        log = c.setdefault("screen_log", [])
        log.append({"device": "tv", "app": "TV", "activity": "watch_tv", "what": f"watching {what}",
                    "since_tick": world.get("tick", 0)})
        del log[:-30]


def on_finished(data, world):
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    t = (data or {}).get("activity_type")
    if not c or t not in ("watch_tv", "watch_movie", "watch_movie_together", "listen_to_music"):
        return
    prog = c.pop("_last_program", None) if t != "listen_to_music" else None   # the activity's gone by now
    mus = c.pop("_last_music", None) if t == "listen_to_music" else None
    f = ensure(c, world)
    from brain.emotion import nudge
    if prog and t != "listen_to_music":
        fav = prog.get("id") in f["tv"]["shows"] or prog.get("genre") in f["tv"]["genres"]
        nudge(c, 3 if fav else 1, f"watched {prog.get('title')}", world)
        _count(c, f, "show", prog.get("id"), f["tv"]["shows"], prog.get("id") in SHOWS)
    if mus and t == "listen_to_music":
        fav = mus.get("id") in f["music"]["artists"] or mus.get("genre") in f["music"]["genres"]
        nudge(c, 3 if fav else 1, f"listened to {mus.get('name')}", world)
        _count(c, f, "artist", mus.get("id"), f["music"]["artists"], mus.get("id") in ARTIST)


def _count(c, f, kind, the_id, favs, real):
    if not the_id or not real:
        return
    k = f"{kind}:{the_id}"
    f["counts"][k] = f["counts"].get(k, 0) + 1
    if f["counts"][k] >= FAVOURITE_AFTER and the_id not in favs:
        favs.append(the_id)
        name = (SHOWS.get(the_id) or {}).get("title") or (ARTIST.get(the_id) or {}).get("name")
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(f"{name} has become one of your favourites.")


# ── for their turn ───────────────────────────────────────────────────────────────────────────────────────────────

def prompt_line(c, world):
    f = ensure(c, world)
    bits = []
    shows = [SHOWS[s]["title"] for s in f["tv"]["shows"][:2] if s in SHOWS]
    if shows or f["tv"]["genres"]:
        bits.append("you like " + (", ".join(shows) + " and " if shows else "")
                    + ", ".join(g.replace("_", " ") for g in f["tv"]["genres"][:3]) + " on TV")
    arts = [ARTIST[a]["name"] for a in f["music"]["artists"][:2] if a in ARTIST]
    bits.append("you listen to " + (", ".join(arts) + " and other " if arts else "")
                + "/".join(g.replace("_", " ") for g in f["music"]["genres"][:3]))
    teams = _team_names(world, f["sports"]["teams"])
    from data.fandom_catalog import ESPORTS_TEAMS, GAMES
    et = {t[0]: t[1] for t in ESPORTS_TEAMS}
    teams += [et[t] for t in (f.get("esports") or {}).get("teams") or [] if t in et]
    if teams:
        bits.append("you follow " + ", ".join(teams))
    gt = {g[0]: g[1] for g in GAMES}
    games = [gt[g] for g in (f.get("games") or {}).get("titles") or [] if g in gt]
    if games:
        bits.append("you play " + ", ".join(games))
    line = ("Tastes: " + "; ".join(bits) + ".") if bits else ""
    insp = [INSP[i["id"]] for i in f["inspirations"] if i.get("id") in INSP]
    if insp:
        line += " You look up to " + " and ".join(f"{i['name']} ({i['outlook']})" for i in insp) \
                + " -- it shapes how you see things."
    return line.strip() or None


def _team_names(world, teams):
    reg = ((world.get("definitions") or {}).get("sports_teams") or {})
    out = []
    for sport, tid in (teams or {}).items():
        name = (reg.get(tid) or {}).get("name") or str(tid).replace("_", " ")
        out.append(name)
    return out[:2]


def describe(c, world):
    """For the inspector's Fandom tab."""
    f = ensure(c, world)
    celebs = ((world.get("definitions") or {}).get("celebrity_registry") or {})
    return {
        "tv": {"genres": f["tv"]["genres"], "dislikes": f["tv"]["dislikes"],
               "shows": [SHOWS[s] for s in f["tv"]["shows"] if s in SHOWS]},
        "music": {"genres": f["music"]["genres"], "dislikes": f["music"]["dislikes"],
                  "artists": [ARTIST[a] for a in f["music"]["artists"] if a in ARTIST]},
        "sports": {"teams": [{"sport": s, "team": n} for s, n in zip((f["sports"]["teams"] or {}).keys(),
                                                                     _team_names(world, f["sports"]["teams"]) + [""] * 9)],
                   "watches": f["sports"]["watches"]},
        "idols": [{"id": i, "name": (celebs.get(i) or {}).get("name") or i, "category": (celebs.get(i) or {}).get("category")}
                  for i in f["idols"]],
        "games": {"genres": (f.get("games") or {}).get("genres") or [],
                  "titles": [{"id": g[0], "title": g[1], "genre": g[2]} for g in __import__("data.fandom_catalog", fromlist=["GAMES"]).GAMES
                             if g[0] in ((f.get("games") or {}).get("titles") or [])],
                  "stats": c.get("game_stats")},
        "esports": [{"id": t[0], "name": t[1], "game": t[2]} for t in __import__("data.fandom_catalog", fromlist=["ESPORTS_TEAMS"]).ESPORTS_TEAMS
                    if t[0] in ((f.get("esports") or {}).get("teams") or [])],
        "inspirations": [dict(INSP[i["id"]], why=i.get("why")) for i in f["inspirations"] if i.get("id") in INSP],
        "recent": list(reversed(f.get("recent") or []))[:12],
        "counts": f.get("counts") or {},
    }


def ensure_all(world):
    for c in (world.get("characters") or {}).values():
        if not c.get("is_workplace_npc"):
            ensure(c, world)


from core.event_bus import subscribe as _subscribe  # noqa: E402

_subscribe("activity_started", on_started)
_subscribe("activity_finished", on_finished)


MUSIC_INTERACTIONS = {"listen_to_music", "play_music"}


def ensure_stereos(world):
    """Once at start: a home with nothing to play music on gets a stereo (surround sound) in the living room."""
    from systems.home_stock import add_furniture
    defs = (world.get("definitions") or {}).get("prop_templates") or {}
    music_templates = {k for k, v in defs.items() if MUSIC_INTERACTIONS & {a.get("interaction") for a in v.get("anchors") or []}}
    for hh in (world.get("households") or {}).values():
        homes = set(hh.get("building_ids") or []) | ({hh.get("home_id")} if hh.get("home_id") else set())
        if not homes or any(p.get("building_id") in homes and p.get("template") in music_templates
                            for p in world.get("props") or []):
            continue
        p = add_furniture(world, hh, "surround_sound", ("living_room", "lounge", "family_room"))
        if p:
            p["added_by"] = "fandom"
            try:
                from sim_loop import _mark_dirty
                _mark_dirty(world, prop_ids={p["id"]})
            except Exception:                             # noqa: BLE001
                pass
