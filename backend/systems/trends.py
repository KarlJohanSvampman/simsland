"""
systems/trends.py -- what society is talking about (the user, 2026-12-17: "a collection of trends in contemporary
society ... mainly tags with associated category and optional subcategory ... 50 things ... tv and social media should
mention these randomly (the category related to the fandom and interests of the sim consuming it); every time it's
mentioned in front of a sim (in person, on calls and messages, or in media) it increases the likelihood that it's
mentioned by this sim in turn").

  world["trends"] = [{"tag", "category", "subcategory", "heat" (0-1), "since_tick"}]   always TREND_COUNT (50)
      Seeded from data/fandom_catalog.py::TREND_POOL. Once a week (refresh): every trend cools a little, the coolest
      CHURN make way for new ones from the pool; each mention anywhere warms one up.
  c["trend_exposure"] = {tag: {"n", "last_tick", "category", "how"}}   how often they've come across it
      TV (watching anything but a kids' show) and social media (scrolling, posting) bring trends up -- the ones in the
      categories they care about (interests(): their fandom, hobbies, age, work) far likelier. Hearing someone say one
      counts too. Each time: a line for them ("On TV they were going on about pickleball").
  mentioning it  the conversation topic "society.trends" offers the one they've come across most, likelier the more
      often (chance 1 - e^(-0.35 n)), and their turn lists what they keep hearing about -- so a sim who's heard about
      cold plunges five times brings it up.
"""

import math
import random
import re

from data.fandom_catalog import TREND_POOL
from systems.build_up import builds

TREND_COUNT = 50
CHURN = 8
SWEEP_S = 600
TV_CHANCE = 0.35                  # per sweep, watching TV
SOCIAL_CHANCE = 0.5               # per sweep, on social media
EXPOSURE_KEPT = 30
SOCIAL_ACTS = {"computer_social_media", "browse_phone", "phone_app", "post_social_media", "like_social_post",
               "comment_on_social_post"}


def trends(world):
    t = world.get("trends")
    if not isinstance(t, list) or len(t) != TREND_COUNT:
        t = _seed(world, t if isinstance(t, list) else [])
    return t


def _seed(world, have, rng=None):
    rng = rng or random.Random(world.get("tick", 0))
    tags = {x.get("tag") for x in have}
    pool = [p for p in TREND_POOL if p[0] not in tags]
    rng.shuffle(pool)
    out = list(have)[:TREND_COUNT]
    while len(out) < TREND_COUNT and pool:
        tag, cat, sub = pool.pop()
        out.append({"tag": tag, "category": cat, "subcategory": sub, "heat": round(rng.uniform(0.2, 0.9), 2),
                    "since_tick": world.get("tick", 0)})
    world["trends"] = out
    return out


def refresh(world, entry=None, rng=random):
    """Once a week: everything cools; the coolest few give way to new ones."""
    t = trends(world)
    for x in t:
        x["heat"] = round(x.get("heat", 0.5) * 0.85, 3)
    t.sort(key=lambda x: x.get("heat", 0))
    gone = t[:CHURN]
    del t[:CHURN]
    world["trends"] = t
    _seed(world, t, rng=rng if isinstance(rng, random.Random) else None)
    for x in world["trends"]:
        if x not in t:
            x["heat"] = round(rng.uniform(0.55, 0.95), 2)   # new: hot
    world["_trends_week"] = _week(world)
    return [g["tag"] for g in gone]


def _week(world):
    cal = world.get("calendar") or {}
    return f"{cal.get('year')}-{(cal.get('day_of_year') or 0) // 7}" if cal.get("day_of_year") is not None else \
        f"{cal.get('year')}-{cal.get('month')}-{(int(cal.get('day') or 1) - 1) // 7}"


# ── who cares about what ─────────────────────────────────────────────────────────────────────────────────────────

_TV_TO_CAT = {"sports": "sports", "esports": "gaming", "cooking": "food", "reality": "social_media", "news": "work",
              "documentary": "outdoors", "nature": "outdoors", "talk_show": "lifestyle", "drama": "tv", "comedy": "tv",
              "crime": "media", "anime": "tv", "sci_fi": "tech", "soap": "tv", "game_show": "tv"}


def interests(c):
    """The trend categories c cares about."""
    f = c.get("fandom") or {}
    out = {"lifestyle", "health"}
    for g in (f.get("tv") or {}).get("genres") or []:
        if _TV_TO_CAT.get(g):
            out.add(_TV_TO_CAT[g])
    if (f.get("music") or {}).get("genres"):
        out.add("music")
    if (f.get("games") or {}).get("genres") or (f.get("esports") or {}).get("teams"):
        out.add("gaming")
    if (f.get("sports") or {}).get("teams"):
        out.add("sports")
    hob = " ".join(str(h.get("name") if isinstance(h, dict) else h) for h in (c.get("hobbies") or [])).lower()
    for word, cat in (("cook", "food"), ("bak", "food"), ("fit", "fitness"), ("run", "fitness"), ("gym", "fitness"),
                      ("garden", "outdoors"), ("hik", "outdoors"), ("knit", "hobbies"), ("craft", "hobbies"),
                      ("board", "hobbies"), ("car", "cars"), ("pet", "pets"), ("dog", "pets"), ("travel", "travel"),
                      ("fashion", "fashion"), ("tech", "tech"), ("comput", "tech"), ("invest", "finance")):
        if word in hob:
            out.add(cat)
    age = float(c.get("age") or 30)
    if 12 <= age < 30:
        out |= {"social_media", "fashion"}
    if age >= 18:
        out |= {"finance"} if age >= 25 else set()
    if c.get("employed"):
        out.add("work")
    if (c.get("style_sense") or 0) >= 0.6:
        out.add("fashion")
    return out


def pick_for(c, world, rng=random):
    """A trend c would come across: weighted by heat, and three times as likely in what they care about."""
    t = trends(world)
    mine = interests(c)
    weights = [max(0.05, x.get("heat", 0.5)) * (3.0 if x.get("category") in mine else 1.0) for x in t]
    return rng.choices(t, weights=weights, k=1)[0] if t else None


def expose(c, world, how, trend=None, rng=random, by=None):
    """c comes across trend (or one picked for them): it counts, the trend warms, and they're told."""
    trend = trend or pick_for(c, world, rng)
    if not trend:
        return None
    ex = c.setdefault("trend_exposure", {})
    e = ex.setdefault(trend["tag"], {"n": 0, "category": trend.get("category")})
    e["n"] += 1
    e["last_tick"] = world.get("tick", 0)
    e["how"] = how
    trend["heat"] = round(min(1.0, trend.get("heat", 0.5) + 0.01), 3)
    if len(ex) > EXPOSURE_KEPT:
        for tag, _ in sorted(ex.items(), key=lambda kv: (kv[1].get("n", 0), kv[1].get("last_tick", 0)))[:len(ex) - EXPOSURE_KEPT]:
            ex.pop(tag, None)
    line = {"tv": f"On TV they were going on about {trend['tag']}.",
            "social": f"Everyone online is posting about {trend['tag']}.",
            "said": f"{str((by or {}).get('name') or 'Someone').split(' ')[0]} brought up {trend['tag']}."}.get(how)
    if line and how != "said":
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)
    return trend


def mention_chance(n):
    return 1 - math.exp(-0.35 * max(0, n))


def most_heard(c, world, k=3):
    """What they keep hearing about that's still trending, most first."""
    live = {x["tag"]: x for x in trends(world)}
    ex = c.get("trend_exposure") or {}
    return [(tag, e) for tag, e in sorted(ex.items(), key=lambda kv: -kv[1].get("n", 0)) if tag in live][:k]


# ── hooks ────────────────────────────────────────────────────────────────────────────────────────────────────────

def sweep(world, entry=None, rng=random):
    """Every 10 minutes: whoever's watching TV or scrolling social media may come across a trend. And the weekly churn."""
    if world.get("_trends_week") and world["_trends_week"] != _week(world):
        refresh(world)
    elif not world.get("_trends_week"):
        trends(world)
        world["_trends_week"] = _week(world)
    for c in (world.get("characters") or {}).values():
        if c.get("off_grid") or c.get("alive") is False:
            continue
        act = c.get("activity") or {}
        t = act.get("type") or ""
        if t in ("watch_tv", "watch_movie", "watch_movie_together") and act.get("phase") != "walking":
            if (act.get("program") or {}).get("genre") in ("kids", "cartoons"):
                continue
            if builds(c, "picks_up_from_tv", TV_CHANCE):
                expose(c, world, "tv", rng=rng)
        elif t in SOCIAL_ACTS or act.get("interaction") in SOCIAL_ACTS:
            if builds(c, "picks_up_from_social", SOCIAL_CHANCE):
                expose(c, world, "social", rng=rng)


def on_speech(data, world):
    """Said in front of someone (in person, on a call, by text): it counts for the listener -- and warms the trend."""
    sp = (world.get("characters") or {}).get((data or {}).get("character_id"))
    li = (world.get("characters") or {}).get((data or {}).get("target_id"))
    text = str((data or {}).get("utterance") or "").lower()
    if not text or not sp:
        return
    for x in trends(world):
        tag = x["tag"].lower()
        words = [w for w in re.findall(r"[a-z0-9']+", tag) if len(w) > 3]
        if tag in text or (len(words) >= 2 and sum(w in text for w in words) >= 2) or (len(words) == 1 and re.search(rf"\b{re.escape(words[0])}\b", text)):
            x["heat"] = round(min(1.0, x.get("heat", 0.5) + 0.02), 3)
            if li is not None:
                expose(li, world, "said", trend=x, by=sp)
            break


def prompt_line(c, world):
    heard = most_heard(c, world)
    if not heard:
        return None
    return "Lately you keep hearing about: " + ", ".join(f"{tag}" + (f" ({e['n']} times)" if e.get("n", 0) > 1 else "")
                                                          for tag, e in heard) + "."


def topic_subject(c, other, world, rng=random):
    """The conversation topic: the trend they've come across most -- likelier the more they've heard it."""
    heard = most_heard(c, world, k=5)
    if not heard:
        return None
    weights = [e.get("n", 1) for _, e in heard]
    tag, e = rng.choices(heard, weights=weights, k=1)[0]
    import zlib
    roll = zlib.crc32(f"{c.get('id')}|{(other or {}).get('id')}|{tag}|{world.get('tick', 0) // 3600}".encode()) % 1000 / 1000
    if roll >= mention_chance(e.get("n", 0)):
        return None
    return {"subject": tag}


def describe(c, world):
    return {"exposure": [{"tag": t, **e} for t, e in sorted((c.get("trend_exposure") or {}).items(),
                                                            key=lambda kv: -kv[1].get("n", 0))],
            "trending": sorted(trends(world), key=lambda x: -x.get("heat", 0))}


from core import scheduler as _scheduler            # noqa: E402
from core.event_bus import subscribe as _subscribe  # noqa: E402

_scheduler.register_recurring("trends", sweep, SWEEP_S, offset=123)
_subscribe("speech_spoken", on_speech)
