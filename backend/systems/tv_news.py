"""
systems/tv_news.py -- a TV someone is watching reads out the news.

The user (2026-12-10): "whenever someone is watching TV we should randomly (no more often than every 5 min) have it
state news from the news cycle ... keep a list of last 10 so they don't repeat and make it that it only ever picks
among the 10 latest ... the TV should speak it as if a character and cause a speech bubble."

Every SWEEP_S, for each TV that someone is watching (a watch_tv activity on it, or sitting relaxing facing it --
systems/stance.py), at most once every MIN_GAP_S and then with a chance each sweep: the TV picks, at random, one of
the 10 latest news items (world["news"], systems/media.py) that it hasn't read out among its last 10, and says it --
prop["current_speech"], drawn as a bubble over the TV (frontend main.js updateProps). Whoever is watching hears it
(staged knowledge: something to think or talk about). Nothing new among the latest 10: it says nothing.
"""

import random

from core import scheduler

OWNER = "tv_news"
SWEEP_S = 60
MIN_GAP_S = 300
CHANCE = 0.35                     # per sweep, once the gap has passed
LATEST = 10
REMEMBER = 10
SHOW_S = 15                       # how long the bubble stays (seconds = ticks)
MAX_CHARS = 170


def _props(world):
    p = world.get("props") or []
    return p.values() if isinstance(p, dict) else p


def watchers(world):
    """{tv prop id: [characters watching it]}"""
    out = {}
    for c in (world.get("characters") or {}).values():
        if c.get("alive") is False or c.get("off_grid"):
            continue
        act = c.get("activity") or {}
        tv = None
        if act.get("type") == "watch_tv" and act.get("phase") != "walking":
            tv = act.get("target_id")
        elif c.get("_relaxing") and c.get("view_target_id"):
            tv = c["view_target_id"]
        if tv and (act.get("program") or {}).get("genre") not in (None, "news"):
            continue                                       # a show or a game on: not the news (systems/fandom.py)
        if tv:
            out.setdefault(tv, []).append(c)
    return out


def pick(world, tv, rng=random):
    news = sorted((n for n in world.get("news") or [] if n.get("headline")), key=lambda n: n.get("tick", 0))[-LATEST:]
    said = set(tv.get("_tv_said") or [])
    fresh = [n for n in news if n.get("id") not in said]
    return rng.choice(fresh) if fresh else None


def line_for(world, item):
    outlet = next((m.get("name") for m in world.get("media") or [] if m.get("id") == item.get("source")), None)
    head = str(item.get("headline") or "").rstrip(".")
    summary = str(item.get("summary") or "").strip()
    text = f"{head}. {summary}" if summary and summary.lower() not in head.lower() else f"{head}."
    if outlet and outlet not in text:
        text = f"{outlet}: {text}"
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS - 1].rstrip() + "…"


def say(world, tv, item, viewers):
    tick = world.get("tick", 0)
    text = line_for(world, item)
    tv["current_speech"] = {"utterance": text, "tick": tick, "expires_at_tick": tick + SHOW_S, "kind": "tv_news",
                            "news_id": item.get("id")}
    said = tv.setdefault("_tv_said", [])
    said.append(item.get("id"))
    del said[:-REMEMBER]
    tv["_tv_news_tick"] = tick
    speaking = world.setdefault("_tv_speaking", [])
    if tv["id"] not in speaking:
        speaking.append(tv["id"])
    for c, clarity in hearers(world, tv, viewers):
        # tagged worth considering: whoever catches it (not too absorbed in something else) gets to think about it
        from systems.attention import consider
        line = f"On the TV: {text}" if c in viewers else f"The TV in the room says: {text}"
        if not consider(c, world, f"news:{item.get('id')}", line, clarity):
            if c in viewers:
                c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)
        seen = c.setdefault("_news_seen", [])
        if item.get("id") not in seen:
            seen.append(item.get("id"))
            del seen[:-30]
    _dirty(world, tv)
    return text


def hearers(world, tv, viewers):
    """[(character, clarity)]: the viewers, and anyone else in the room who catches it -- by distance, walls, what
    they're busy with and the noise around them (systems/attention.py)."""
    from systems.attention import adjust
    out = [(c, adjust(c, world, 1.0, "medium", tv.get("id"))[0]) for c in viewers]
    for c in (world.get("characters") or {}).values():
        if c in viewers or c.get("off_grid") or c.get("x") is None or c.get("building_id") != tv.get("building_id"):
            continue
        if tv.get("room_id") and c.get("room_id") and c.get("room_id") != tv.get("room_id"):
            continue
        d = abs((c.get("x") or 0) - (tv.get("x") or 0)) + abs((c.get("y") or 0) - (tv.get("y") or 0))
        base = max(0.0, 1 - d / 6.0)
        clarity, _ = adjust(c, world, base, "medium", tv.get("id"))
        if clarity >= 0.3:
            out.append((c, clarity))
    return out


def _dirty(world, tv):
    try:
        from sim_loop import _mark_dirty
        _mark_dirty(world, prop_ids=[tv["id"]])
    except Exception:                                     # noqa: BLE001
        pass


def expire(world, entry=None):
    """The bubble goes once its time is up (every few seconds, over the TVs that are speaking)."""
    speaking = world.get("_tv_speaking") or []
    if not speaking:
        return
    tick = world.get("tick", 0)
    by_id = {p.get("id"): p for p in _props(world)}
    for pid in list(speaking):
        tv = by_id.get(pid)
        sp = (tv or {}).get("current_speech")
        if not tv or not sp or tick >= sp.get("expires_at_tick", 0):
            if tv and sp:
                tv["current_speech"] = None
                _dirty(world, tv)
            speaking.remove(pid)


def sweep(world, entry=None, rng=random):
    tick = world.get("tick", 0)
    by_tv = watchers(world)
    for tv in _props(world):
        viewers = by_tv.get(tv.get("id"))
        on = bool(viewers)                            # a TV being watched is a sound in the room (perception, attention)
        if bool(tv.get("active_sound")) != on and (on or tv.get("active_sound") == "the TV"):
            tv["active_sound"] = "the TV" if on else None
            tv["active_sound_volume"] = "medium"
            _dirty(world, tv)
        if not viewers:
            continue
        if tick - (tv.get("_tv_news_tick") or -10 ** 9) < MIN_GAP_S or rng.random() >= CHANCE:
            continue
        item = pick(world, tv, rng)
        if item:
            say(world, tv, item, viewers)


scheduler.register_recurring(OWNER, sweep, SWEEP_S, 9)
scheduler.register_recurring(OWNER + ":expire", expire, 5, 1)
