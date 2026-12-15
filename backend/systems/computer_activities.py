"""
systems/computer_activities.py -- more to do on a computer than work and journaling (the user, 2026-12-15: "there
should be a generic like surfing the web, downloading media files, searching the web (different from surfing, should
have a specific category or context), job searching, shopping, gaming -- the kids should definitely do gaming rather
than writing their journal"; "one computer based activity that revolves around AI generation, and also streaming on
ClipTube or TickTack").

Actions (systems/action_registry.py, routed in systems/action_router.py through _require_phone_or_computer, which walks
them to the home computer first):
  computer_browse_web      surfing: wherever the links take them, from what they're into
  computer_search_web      looking for something specific (detail = what); sorted into a category (how-to, recipe,
                           product, place, person, health, school, news, jobs, hobby, general)
  computer_download_media  a song, album, film, show, game or e-book; paid or pirated, by who they are
  computer_ai_generation   having an AI make an image / song / story / video / homework (detail = what, prompt)
  computer_stream          streaming or posting on ClipTube (long videos, live streams) or TickTack (short clips)
  computer_social_media    Facetube: what friends and family posted (the real posts, seen -- rumours in them count)
  computer_debate          XTwat: arguing politics / society with strangers, from what they believe; it riles some up
                           and calms others (the user, 2026-12-15: "political/social discussion on XTwat or Facetube
                           for social updates")

Each sets act["screen_results"] = {"summary", "items", ...}, which the screen log shows (systems/screen_activity.py).
"""

import random

MINUTES = {"computer_social_media": 20, "computer_debate": 30, "computer_browse_web": 40, "computer_search_web": 15, "computer_download_media": 20,
           "computer_ai_generation": 30, "computer_stream": 60}

PLATFORMS = {
    "cliptube": {"name": "ClipTube", "kind": "videos and live streams", "minutes": 60},
    "ticktack": {"name": "TickTack", "kind": "short clips", "minutes": 25},
}

SEARCH_CATEGORIES = [
    ("how_to", ("how to", "how do", "fix", "repair", "tutorial", "guide", "install")),
    ("recipe", ("recipe", "cook", "bake", "dinner", "meal", "food")),
    ("product", ("buy", "price", "cheap", "best ", "review", "deal", "sale")),
    ("place", ("near", "where", "restaurant", "bar", "park", "store", "open", "address")),
    ("health", ("symptom", "pain", "sick", "doctor", "medicine", "rash", "fever", "pregnan", "addict", "withdrawal")),
    ("school", ("homework", "math", "essay", "history", "science", "school", "test", "exam")),
    ("news", ("news", "happened", "today", "election", "accident")),
    ("jobs", ("job", "hiring", "salary", "career", "work as")),
    ("drugs", ("drug", "weed", "cocaine", "pills", "dealer", "get high", "darknet", "dark web")),
]

INTEREST_SITES = {
    "video_games": ["a forum about game builds", "patch notes for a game they play", "a speedrun leaderboard"],
    "painting": ["a gallery of watercolours", "a blog about brushes and paper"],
    "cooking": ["a recipe blog", "a video on knife skills"],
    "music": ["a band's tour page", "lyrics and chords for a song they like"],
    "sports": ["last night's results", "a transfer rumour thread"],
}
GENERAL_SITES = ["a list of weird facts", "a news site's front page", "a meme page", "a long article about space",
                 "a quiz about which city they should live in", "a forum argument about nothing", "a celebrity gossip site",
                 "a wiki rabbit hole that started with sharks", "a page of funny animal videos", "a travel blog",
                 "a page of optical illusions", "a home tour of a mansion", "a conspiracy forum", "online reviews of a film"]
KID_SITES = ["a page of dinosaur facts", "a cartoon site", "videos of people unboxing toys", "a site of online games",
             "a page about how volcanoes work", "funny cat videos"]

MEDIA = {
    "song": (1, 0.99), "album": (1, 9.99), "film": (2, 14.99), "movie": (2, 14.99), "show": (3, 19.99),
    "series": (3, 19.99), "game": (5, 29.99), "ebook": (1, 7.99), "book": (1, 7.99), "audiobook": (2, 12.99),
}
PIRATES = {"rebellious", "dishonest", "thrifty", "frugal", "rule_breaker", "non_conformist", "manipulative",
           "hacker", "greedy", "impulsive", "reckless"}
HONEST = {"honest", "law_abiding", "conformist", "principled", "conscientious"}

AI_KINDS = [("image", ("image", "picture", "drawing", "photo", "art", "portrait", "wallpaper", "meme")),
            ("song", ("song", "music", "beat", "track", "lyrics")),
            ("video", ("video", "clip", "animation", "movie")),
            ("homework", ("homework", "essay", "assignment", "report")),
            ("story", ("story", "poem", "text", "letter", "speech", "joke"))]


def _traits(c):
    return set((c.get("traits") or []) + (c.get("personality_traits") or []) + (c.get("behavior_tags") or []))


def _age(c):
    try:
        return float(c.get("age") or 30)
    except (TypeError, ValueError):
        return 30.0


def _detail(action, *keys):
    for k in keys + ("detail", "what", "query", "search", "topic", "target_description"):
        v = (action or {}).get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def browse(c, world, action, rng=random):
    pages = []
    for h in c.get("hobbies") or []:
        hid = h if isinstance(h, str) else (h or {}).get("id")
        pages += INTEREST_SITES.get(hid or "", [])
    pool = KID_SITES if _age(c) < 13 else GENERAL_SITES
    pages = rng.sample(pages, min(2, len(pages))) + rng.sample(pool, 3)
    rng.shuffle(pages)
    return {"summary": f"surfed {len(pages)} pages", "items": pages, "what": "surfing the web"}


def search_category(text):
    t = (text or "").lower()
    for cat, words in SEARCH_CATEGORIES:
        if any(w in t for w in words):
            return cat
    return "general"


def search(c, world, action, rng=random):
    q = _detail(action, "query", "search")
    if not q:
        return {"summary": "searched for nothing in particular", "items": [], "what": "searching the web",
                "category": "general"}
    cat = search_category(q)
    found = [f"{rng.randint(3, 40)}0,000 results for \"{q}\""]
    if cat == "drugs":
        # where to get it: points at the darknet market and hints at people who sell (systems/drug_contacts.py)
        try:
            from systems.drug_contacts import search_hint
            found.append(search_hint(c, world, rng))
        except Exception:                                 # noqa: BLE001
            pass
    else:
        found.append({"how_to": "a step-by-step guide", "recipe": "three recipes with photos",
                      "product": "a comparison of prices and reviews", "place": "a map with opening hours",
                      "health": "a medical site and a scary forum thread", "school": "an explanation with examples",
                      "news": "today's articles", "jobs": "listings and salary figures",
                      "general": "an encyclopedia page"}.get(cat, "a few pages"))
    for other in (world.get("characters") or {}).values():   # looked someone up
        name = other.get("name") or ""
        if name and (name.lower() in q.lower() or (name.split(" ")[0].lower() == q.lower().strip())):
            cat = "person"
            found = [f"{name}'s public profile", "a few tagged photos"] + (
                [f"works as {other.get('job_title')}"] if other.get("job_title") else [])
            break
    c.setdefault("knowledge", []).append({"topic": q, "summary": f"looked it up online ({cat.replace('_', ' ')})",
                                          "tick": world.get("tick", 0)})
    del c["knowledge"][:-30]
    return {"summary": f"searched for \"{q}\" ({cat.replace('_', ' ')})", "items": found, "category": cat,
            "query": q, "what": f"searching the web for {q}"}


def download(c, world, action, rng=random):
    what = _detail(action) or rng.choice(["a song", "a film", "an album", "a game"])
    kind = next((k for k in MEDIA if k in what.lower()), "song")
    _, price = MEDIA[kind]
    t = _traits(c)
    pirate_p = 0.25 + 0.2 * len(t & PIRATES) - 0.3 * len(t & HONEST) + (0.3 if _age(c) < 18 else 0)
    if float(c.get("cash") or c.get("money") or 0) < price:
        pirate_p += 0.4
    pirated = rng.random() < max(0.02, min(0.95, pirate_p))
    paid = 0.0
    if not pirated:
        try:
            from systems.personal_items import pay_from_wallet
            if pay_from_wallet(c, world, price):
                paid = price
            else:
                pirated = True
        except Exception:                                 # noqa: BLE001
            pirated = True
    entry = {"what": what, "kind": kind, "pirated": pirated, "paid": paid, "tick": world.get("tick", 0)}
    c.setdefault("media_library", []).append(entry)
    del c["media_library"][:-60]
    items = [f"{what} ({kind})", "pirated, from a torrent site" if pirated else f"bought for ${paid:.2f}"]
    if pirated and rng.random() < 0.08:
        # a virus came with it: the computer gets slow and someone may notice
        from systems.personal_items import home_computer
        pc = home_computer(c, world)
        if pc:
            pc.setdefault("states", {})["infected"] = {"since_tick": world.get("tick", 0), "by": c["id"]}
            items.append("the download came with something nasty -- the computer is acting up")
    return {"summary": f"downloaded {what}", "items": items, "what": f"downloading {what}",
            "pirated": pirated}


def ai_generate(c, world, action, rng=random):
    what = _detail(action, "prompt") or "a picture"
    kind = next((k for k, words in AI_KINDS if any(w in what.lower() for w in words)), "image")
    skill = 0.4 + (0.2 if _traits(c) & {"creative", "intelligent", "tech_savvy", "curious"} else 0)
    quality = round(min(1.0, max(0.05, rng.gauss(skill, 0.2))), 2)
    words = "great" if quality > 0.75 else "decent" if quality > 0.45 else "weird and off"
    creation = {"kind": kind, "prompt": what, "tool": "AI", "quality": quality, "tick": world.get("tick", 0)}
    c.setdefault("creations", []).append(creation)
    del c["creations"][:-40]
    items = [f"{kind}: {what}", f"came out {words}"]
    if kind == "homework":
        creation["is_homework"] = True
        items.append("it would pass as their own work -- unless a teacher looks closely")
    return {"summary": f"had an AI make {kind if kind != 'homework' else 'their homework'}", "items": items,
            "what": f"generating {kind} with AI", "quality": quality}


def stream(c, world, action, rng=random):
    p = _detail(action, "platform")
    key = "ticktack" if "tick" in p.lower() or "short" in p.lower() else (
        "cliptube" if "clip" in p.lower() else ("ticktack" if _age(c) < 25 and rng.random() < 0.5 else "cliptube"))
    plat = PLATFORMS[key]
    content = _detail(action, "content") or rng.choice(
        ["playing a game", "talking about their day", "a dance", "a prank", "cooking", "a review"])
    if content.lower() in ("cliptube", "ticktack"):
        content = "talking about their day"
    ch = c.setdefault("channels", {}).setdefault(key, {"platform": plat["name"], "followers": 0, "posts": 0,
                                                       "views": 0, "started_tick": world.get("tick", 0)})
    t = _traits(c)
    pull = 1.0 + 0.5 * len(t & {"charismatic", "funny", "attractive", "confident", "creative", "playful"}) \
        - 0.4 * len(t & {"shy", "awkward", "boring", "anxious"})
    base = (ch["followers"] * rng.uniform(0.05, 0.4)) + rng.uniform(0, 30 if key == "ticktack" else 12)
    views = int(max(0, base * pull * (rng.uniform(5, 40) if rng.random() < 0.03 else 1)))  # now and then it takes off
    new = int(views * rng.uniform(0.01, 0.08))
    ch["followers"] += new
    ch["posts"] += 1
    ch["views"] += views
    ch["last"] = {"content": content, "views": views, "tick": world.get("tick", 0)}
    items = [f"{plat['name']}: {content}", f"{views} views, +{new} followers ({ch['followers']} in all)"]
    if views > 5000:
        items.append("it went viral")
    return {"summary": f"{'streamed' if key == 'cliptube' else 'posted a clip'} on {plat['name']}", "items": items,
            "what": f"{'streaming' if key == 'cliptube' else 'making a clip'} on {plat['name']}: {content}",
            "platform": plat["name"], "views": views}


DEBATE_TOPICS = ["taxes", "immigration", "the police", "climate", "school curriculum", "housing prices", "the mayor",
                 "free speech", "vaccines", "welfare", "the minimum wage", "religion in schools", "gun laws"]
HOTHEADS = {"hot_tempered", "aggressive", "argumentative", "stubborn", "opinionated", "cynical", "contrarian",
            "non_conformist", "rebellious", "fanatical"}
CALM = {"calm", "wise", "tactful", "diplomatic", "agreeable", "easygoing", "patient"}


def facetube(c, world, action, rng=random):
    """The feed: newest posts by people they know (else anyone's), each really seen (social_media.view_post)."""
    from systems import social_media as SM
    known = set((c.get("relationships") or {}).keys())
    chars = world.get("characters") or {}
    feed = [p for p in SM.recent_feed(world, 40) if p.get("author_id") != c["id"]]
    mine = [p for p in feed if p.get("author_id") in known] or feed
    items = []
    for p in mine[:6]:
        SM.view_post(c, world, p["id"])
        who = ((chars.get(p.get("author_id")) or {}).get("name") or "someone").split(" ")[0]
        items.append(f"{who}: {str(p.get('text') or '')[:80]}")
    if not items:
        items = ["nothing new from anyone they know -- ads and suggested pages"]
    return {"summary": f"caught up on Facetube ({len(mine[:6])} posts)", "items": items, "what": "on Facetube",
            "platform": "Facetube"}


def debate(c, world, action, rng=random):
    """XTwat: a thread about a topic they care about; what they believe sets their side."""
    defs = (world.get("definitions") or {}).get("belief_templates") or {}
    beliefs = [defs[b] for b in c.get("held_beliefs") or [] if b in defs and
               defs[b].get("category") in ("ideology", "religion", "conspiracy", "prejudice")]
    topic = _detail(action, "topic")
    side = None
    if beliefs:
        b = rng.choice(beliefs)
        side = b.get("name")
        topic = topic or f"{side.lower()} views"
    topic = topic or rng.choice(DEBATE_TOPICS)
    t = _traits(c)
    heat = 0.4 + 0.15 * len(t & HOTHEADS) - 0.15 * len(t & CALM)
    heated = rng.random() < max(0.05, min(0.95, heat))
    replies = rng.randint(0, 40 if heated else 8)
    if heated:
        c["stress"] = min(100, float(c.get("stress") or 0) + rng.uniform(3, 10))
        try:
            from brain.emotion import nudge
            nudge(c, rng.uniform(6, 15), f"a heated argument on XTwat about {topic}", world)
        except Exception:                                 # noqa: BLE001
            pass
    else:
        c["stress"] = max(0, float(c.get("stress") or 0) - rng.uniform(0, 3))
    rec = {"platform": "XTwat", "topic": topic, "side": side, "heated": heated, "replies": replies,
           "tick": world.get("tick", 0)}
    c.setdefault("online_debates", []).append(rec)
    del c["online_debates"][:-20]
    items = [f"thread about {topic}" + (f" (as a {side})" if side else ""),
             (f"got into a shouting match -- {replies} replies, they're fuming" if heated
              else f"made their point -- {replies} replies, mostly fine")]
    return {"summary": f"argued about {topic} on XTwat", "items": items, "what": f"arguing about {topic} on XTwat",
            "platform": "XTwat", "heated": heated}


RUN = {"computer_social_media": facetube, "computer_debate": debate, "computer_browse_web": browse, "computer_search_web": search, "computer_download_media": download,
       "computer_ai_generation": ai_generate, "computer_stream": stream}


def run(c, world, action):
    """Called by the route once they're at a device and the activity is set: fills its results."""
    kind = (action or {}).get("type")
    fn = RUN.get(kind)
    if not fn:
        return None
    res = fn(c, world, action)
    act = c.get("activity") or {}
    act["screen_results"] = res
    if res.get("platform") == "ClipTube":
        act["duration"] = PLATFORMS["cliptube"]["minutes"] * 60
    return res
