"""
systems/politics_personal.py -- where each of them stands politically, and what moves it.

The user (2026-12-28): "everyone to have a political inclination of: Conservative, Moderate/Neutral, Progressive, Socialist,
Anti-Democracy (Authoritarian) ... a special entity outside of beliefs but I want it to work sort of the same way in terms of
conviction ... all of them to have individual conviction score, and the one with the most will be the currently active" -- "whenever
there's an argument for or against one political inclination and the sim agrees we will add or subtract points" -- "between 0 and 2
areas of politics that the sims are especially attentive to ... match the persona somehow" -- "whichever sim made the better and/or the
more arguments, and answered more follow-ups or asked more follow-ups" -- and after a conversation about something else, "let the AI
decide how likely that the other sim is trying to make a political point and if ... more likely than not, attempt to start a political
argument around the best matching area".

    c["politics"] = {"conviction": {inclination: -100..100}, "areas": [0-2], "log": [{"tick", "id", "by", "why"}]}

definitions.json: political_inclinations, political_areas (also the topics of the conversation category "politics"), politics_rules.

    of(c, world)              made the first time, from their traits and beliefs, with some chance in it; a child starts from its parents
    active(c, world)          the one they are surest of
    read_later(...)           a conversation with politics in it: the AI lists the arguments (llm/politics_reader.py), judged() applies them:
                                agreed with an argument      -> its inclination up (for) or down (against); more in an area they follow
                                who came off best            -> better arguments, more of them, more questions asked and answered:
                                                                the other moves toward what they argued for, and is less sure of their own
    heard_news(c, item)       bad news in an area they follow
    made_a_point(...)         they take it the other was making a political point: they mean to take it up (take_up, topic_lists.plan)
"""

import random
import re

OWNER = "politics_personal"
LEAST, MOST, LOG_KEPT, TAKE_UP_S = -100.0, 100.0, 40, 12 * 3600
DEFAULTS = {"most_areas": 2, "min_age": 13, "agreed_points": 4, "attentive_percent": 150, "won_over": 5, "lost": -5, "held_up": 3,
            "news_percent": 100, "political_point_over": 50, "persona_spread": 12}


def _section(world, name):
    from systems.meters import section
    return section(world, name)


def rules(world=None):
    return {**DEFAULTS, **{k: v for k, v in _section(world, "politics_rules").items() if isinstance(v, (int, float))}}


def inclinations(world=None):
    return _section(world, "political_inclinations")


def areas(world=None):
    return _section(world, "political_areas")


def _first(c):
    return str((c or {}).get("name") or "someone").split(" ")[0]


def _clamp(v):
    return round(max(LEAST, min(MOST, v)), 1)


def able(c, world=None):
    return bool(c) and c.get("alive") is not False and (c.get("age") or 0) >= rules(world)["min_age"]


# ── who they are ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _persona_areas(c, world, traits, rng):
    """The areas that go with who they are: how many is chance."""
    job = c.get("job")
    job = " ".join(str(x) for x in ((job.get("title"), job.get("id"), job.get("name")) if isinstance(job, dict) else (job,)) if x).lower() + " " + str(c.get("job_template_id") or "").lower()
    worries = {t for w in (c.get("worry_cases") or {}).values() for t in w.get("tags") or []}
    score = {k: 3 * len(traits & set(a.get("traits") or [])) + 4 * any(j in job for j in a.get("jobs") or []) + min(2, len(worries & set(a.get("tags") or [])))
             + rng.uniform(0, 2) for k, a in areas(world).items()}
    n = rng.choice(range(int(rules(world)["most_areas"]) + 1))
    return sorted(score, key=score.get, reverse=True)[:n]


def of(c, world, _depth=0):
    p = c.get("politics")
    if isinstance(p, dict) and p.get("conviction"):
        if (c.get("age") or 0) >= rules(world)["min_age"] and p.get("areas") is None:    # old enough to follow something by now
            p["areas"] = _persona_areas(c, world, _traits(c), random.Random(f"{c.get('id')}:areas"))
        return p
    I, rng, traits = inclinations(world), random.Random(f"{c.get('id')}:politics"), _traits(c)
    if not I:
        return {"conviction": {}, "areas": [], "log": []}
    spread = rules(world)["persona_spread"]
    conv = {k: sum(n for t, n in (i.get("traits") or {}).items() if t in traits) + sum(n for b, n in (i.get("beliefs") or {}).items() if b in (c.get("held_beliefs") or []))
            + rng.uniform(-spread, spread) for k, i in I.items()}
    young = (c.get("age") or 0) < 18
    if young and not _depth:                              # what they hear at home, before anything of their own
        try:
            from systems.child_care import _find_parents_for_child
            homes = [of(x, world, 1)["conviction"] for x in _find_parents_for_child(c, world)]
        except Exception as exc:                          # noqa: BLE001
            print(f"[politics] {c.get('id')}: {exc!r}")
            homes = []
        if homes:
            conv = {k: v * 0.5 + 0.5 * sum(h.get(k, 0) for h in homes) / len(homes) for k, v in conv.items()}
    p = c["politics"] = {"conviction": {k: _clamp(v) for k, v in conv.items()},
                         "areas": _persona_areas(c, world, traits, rng) if (c.get("age") or 0) >= rules(world)["min_age"] else None, "log": []}
    return p


def _traits(c):
    return {*(c.get("traits") or []), *(c.get("personality_traits") or [])}


def active(c, world):
    v = of(c, world)["conviction"]
    return max(v, key=v.get) if v else None


def firmness(v):
    return "through and through" if v > 50 else "firmly" if v > 15 else "somewhat" if v >= -15 else "only half-heartedly"


def lean(c, world):
    """'conservative, firmly; follows crime and education closely'"""
    a = active(c, world)
    if not a:
        return ""
    p = of(c, world)
    out = f"{str(inclinations(world)[a].get('name') or a).lower()}, {firmness(p['conviction'][a])}"
    follows = [str((areas(world).get(k) or {}).get("name") or k).lower() for k in p.get("areas") or []]
    return out + (f"; follows {' and '.join(follows)} closely" if follows else "")


def prompt_line(c, world):
    if not able(c, world) or not active(c, world):
        return None
    from systems import diplomacy, policies
    return " ".join(x for x in (f"Politically you are {lean(c, world)}.", policies.prompt_line(c, world), diplomacy.prompt_line(c, world)) if x)


def move(c, world, inc, by, why, area=None):
    """More or less convinced of one of them; more so in an area they follow. Which one is active follows from that."""
    p = of(c, world)
    if inc not in p["conviction"] or not by:
        return 0
    if area and area in (p.get("areas") or []):
        by *= rules(world)["attentive_percent"] / 100
    was, before = p["conviction"][inc], active(c, world)
    p["conviction"][inc] = _clamp(was + by)
    got = round(p["conviction"][inc] - was, 1)
    if got:
        p["log"] = p["log"][-(LOG_KEPT - 1):] + [{"tick": world.get("tick", 0), "id": inc, "by": got, "why": str(why)[:140]}]
    now = active(c, world)
    if now != before:
        from brain.memory import store_memory
        name = str(inclinations(world)[now].get("name") or now).lower()
        store_memory(c, f"I've changed my mind about politics: I'm more {name} than anything else now.", importance=0.6, tags=["politics"],
                     tick=world.get("tick", 0), source="internal")
    return got


# ── conversations ─────────────────────────────────────────────────────────────────────────────────────────────────────

def lines_of(text):
    """'Anna: Hi.\\nBo: Hey.' -> [("Anna", "Hi."), ...]"""
    return [(m.group(1), m.group(2)) for m in (re.match(r"^\s*([^:\n]{1,40}):\s*(.+)$", x) for x in str(text or "").splitlines()) if m]


def follow_ups(text, name):
    """(asked, answered) by this one: questions after the first line, and answers given right after being asked."""
    ls, me, asked, answered = lines_of(text), name.lower(), 0, 0
    for i, (who, said) in enumerate(ls):
        if who.lower() != me:
            continue
        asked += bool(i and "?" in said)
        if i and ls[i - 1][0].lower() != me and ls[i - 1][1].rstrip(' "').endswith("?") and len(said.split()) >= 4:
            answered += 1
    return asked, answered


def read_later(world, conv_id, a, b, text, talk=None):
    """Once for each conversation, whoever asks for it."""
    if not able(a, world) or not able(b, world) or len(lines_of(text)) < 4:
        return
    from core import scheduler
    done = world.setdefault("_politics_read", [])
    if conv_id in done:
        return
    done.append(conv_id)
    del done[:-60]
    scheduler.schedule_in(world, f"{OWNER}:{conv_id}", "read", 5, {"a": a["id"], "b": b["id"], "text": str(text)[-3500:], "tries": 0,
                                                                   "category": (talk or {}).get("category"), "topic": (talk or {}).get("topic")})


def _read(world, entry):
    from core import scheduler
    from systems import bg_llm
    from llm.politics_reader import arguments
    d, chars = dict(entry.get("payload") or {}), world.get("characters") or {}
    a, b = chars.get(d.get("a")), chars.get(d.get("b"))
    if not a or not b or d.get("tries", 0) >= 60:
        return
    key = f"politics:{entry['owner']}"
    ready, got = bg_llm.take(key)
    if ready and got is not None:
        judged(world, a, b, got, d["text"])
        return
    if not bg_llm.is_pending(key):
        bg_llm.submit(key, arguments, {"a": _first(a), "b": _first(b), "text": d["text"], "category": d.get("category"), "topic": d.get("topic"),
                                       "inclinations": {k: v.get("description", "") for k, v in inclinations(world).items()},
                                       "areas": {k: v.get("description", "") for k, v in areas(world).items()}})
    scheduler.schedule_in(world, entry["owner"], "read", 10, dict(d, tries=d.get("tries", 0) + 1))


def _stands_for(args, side):
    """What this side mostly argued for."""
    n = {}
    for x in args:
        if x["by"] == side and x["way"] == "for":
            n[x["inclination"]] = n.get(x["inclination"], 0) + 1
    return max(n, key=n.get) if n else None


def judged(world, a, b, got, text):
    """got: {"arguments": [{"by": "a"|"b", "area", "inclination", "way": "for"|"against", "point", "taken": "agrees"|"disagrees"|None}],
    "better": "a"|"b"|None}. Returns the side that came off best, if any."""
    args, r, who = got.get("arguments") or [], rules(world), {"a": a, "b": b}
    if not args:
        return None
    for x in args:
        if x.get("taken") == "agrees":
            to, by = who["b" if x["by"] == "a" else "a"], who[x["by"]]
            move(to, world, x["inclination"], r["agreed_points"] * (1 if x["way"] == "for" else -1),
                 f"agreed with {_first(by)}" + (f": {x['point']}" if x.get("point") else ""), x.get("area"))
    score = {}
    for s in ("a", "b"):
        asked, answered = follow_ups(text, _first(who[s]))
        score[s] = sum(1 for x in args if x["by"] == s) + 0.5 * (asked + answered) + (2 if got.get("better") == s else 0)
    if abs(score["a"] - score["b"]) < 1:
        return None
    win = "a" if score["a"] > score["b"] else "b"
    w, l, mine, theirs = who[win], who["b" if win == "a" else "a"], _stands_for(args, win), _stands_for(args, "b" if win == "a" else "a")
    area = next((x.get("area") for x in args if x["by"] == win), None)
    if mine:
        move(w, world, mine, r["held_up"], f"held their own against {_first(l)}", area)
        move(l, world, mine, r["won_over"], f"{_first(w)} made the stronger case", area)
    if theirs and theirs != mine:
        move(l, world, theirs, r["lost"], f"{_first(w)} made the stronger case", area)
    return win


def finished(world, conv, a, b, lines, talk):
    """systems/topic_lists.py: a conversation they had chosen politics for."""
    for x, y in ((a, b), (b, a)):
        (x.get("_take_up") or {}).pop(y["id"], None)
    chars = world.get("characters") or {}
    read_later(world, conv["id"], a, b, "\n".join(f"{_first(chars.get(l.get('speaker')))}: {l.get('utterance')}" for l in lines[-40:]), talk)


def made_a_point(c, other, world, got, conv_id, text, talk=None):
    """systems/impressions.py: how likely c thinks it is that other was making a political point, in a conversation about something else.
    More likely than not: c means to take it up with them, and what was said counts as an argument."""
    p = got.get("political") or {}
    if (p.get("likely") or 0) <= rules(world)["political_point_over"] or p.get("area") not in areas(world) or not able(c, world) or not able(other, world):
        return False
    if conv_id:
        read_later(world, conv_id, c, other, text, talk)
    from systems.topic_lists import topics_for
    if p["area"] not in topics_for(c, other, world, "politics"):
        return False                                      # not something they talk about
    c.setdefault("_take_up", {})[other["id"]] = {"area": p["area"], "point": p.get("point"), "tick": world.get("tick", 0)}
    from brain.cognition_scheduler import wake_character
    about = str(areas(world)[p["area"]].get("name") or p["area"]).lower()
    wake_character(c, world, "political_point", {"line": f"{_first(other)} was making a political point about {about}"
                                                         + (f" ({p['point']})" if p.get("point") else "") + ". You want to take that up with them."})
    return True


def take_up(c, other_id, world):
    t = (c.get("_take_up") or {}).get(other_id)
    if t and world.get("tick", 0) - t["tick"] > TAKE_UP_S:
        del c["_take_up"][other_id]
        return None
    return t


def brief(a, b, world):
    """For the one who writes the conversation."""
    out = [f"Politically {_first(x)} is {lean(x, world)}." for x in (a, b) if able(x, world)]
    from systems import policies as P
    from systems.promises import line
    now = P.in_office(world)
    out += [x for x in (line(world),) if x]
    if now:
        out.append("Decided in the country, and to talk about by name: " + "; ".join(P.title(world, p) for p in now[-12:]) + ".")
        for x in (a, b):
            got = P.strongest(x, world, 3, 20) if able(x, world) else []
            out += [f"{_first(x)} is " + ", ".join(f"{P.in_words(v)} \"{P.title(world, p)}\"" for v, p in got) + "."] if got else []
    return out + ["Each argues from that, with real reasons and examples, asks the other to explain and answers what is asked. When a point is good they can say "
                  "they agree with it, even if it isn't their side's."]


# ── the news ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def area_of(world, tags):
    tags = {str(t).lower() for t in tags or []}
    n = {k: len(tags & set(a.get("tags") or [])) for k, a in areas(world).items()}
    best = max(n, key=n.get) if n else None
    return best if best and n[best] else None


def news_on(c, world, area):
    from systems.news_habit import seen
    want = set((areas(world).get(area) or {}).get("tags") or [])
    return [str(n.get("headline"))[:110] for n in reversed(seen(c, world)) if n.get("headline") and want & {str(t).lower() for t in n.get("tags") or []}][:2]


def heard_news(c, world, item):
    """Bad news in an area they follow speaks for some and against others (political_areas[...].bad_news)."""
    if (item or {}).get("sentiment") != "negative" or not able(c, world):
        return
    a = area_of(world, item.get("tags"))
    if a and a in (of(c, world).get("areas") or []):
        for inc, n in (areas(world)[a].get("bad_news") or {}).items():
            move(c, world, inc, n * rules(world)["news_percent"] / 100, f"in the news: {item.get('headline')}")


from core import scheduler as _scheduler                      # noqa: E402

_scheduler.register(OWNER, _read)
