"""
systems/pending_choices.py -- the larger decisions they are weighing up.

The user (2026-12-28): "a list of pending choices, max 3 ... a score for each where conversations on the matter and people's opinion
might raise it or lower it, starting each at 0 and then rolling also every week on whether to make the choice (these ought to be larger
decisions) and which one, where the score is also percentage of probability of each so lets have a max score actually that is divided
among all three, suggestions for change ... should add new things to the list, and replace the one at the bottom ... they can also
spend research activity and then it will select one of these randomly to make a pro/con list ... at the end of the activity randomize
whether it's lifted or not".

    c["pending_choices"]  [{"id", "what", "kind", "why", "from", "score", "since", "lists": [{"tick", "pros", "cons", "lifted"}],
                            "log": [{"tick", "by", "why"}]}]           the likeliest first, at most `most`
    c["choices_made"]     [{"tick", "what", "kind", "score"}]           told in their prompt for a while (prompt_line)

The scores add up to `score_total` (100) at most: more for one is taken from the others when there is nothing left. Once a week one
throw of 0-100 falls on one of them, or on none: 30 is a 30% chance. The numbers: definitions.json, choice_rules.

Where they come from: a conversation in which someone suggests a change (read by llm/conversation_tags.py), and, when there is room at
the weekly look, something the AI thinks up from their life. How the others see it moves it, more if they think well of them.
"""

import random
import re
import uuid

OWNER = "pending_choices"
WEEK_S = 7 * 86400
MIN_AGE = 13
KINDS = ("job", "study", "home", "purchase", "travel", "family", "relationship", "health", "project", "lifestyle")
DEFAULTS = {"most": 3, "score_total": 100, "support": 10, "against": -10, "research_lift": 10, "research_lift_chance": 50, "research_chance": 50}
TOLD_FOR_S = 14 * 86400
LOG_KEPT = 12


def rules(world=None):
    from systems.meters import section
    return {**DEFAULTS, **{k: v for k, v in section(world, "choice_rules").items() if isinstance(v, (int, float))}}


def able(c):
    return bool(c) and c.get("alive") is not False and not c.get("is_workplace_npc") and (c.get("age") or 0) >= MIN_AGE


def of(c):
    return c.setdefault("pending_choices", [])


def get(c, cid):
    return next((x for x in c.get("pending_choices") or [] if x["id"] == cid), None)


def _first(c):
    return str((c or {}).get("name") or "someone").split(" ")[0]


def _words(t):
    return {w[:5] for w in re.findall(r"[a-z]{4,}", str(t or "").lower())} - {"start", "getti", "their", "about", "with"}


def like(c, what):
    """One on the list that is the same thing in other words."""
    w = _words(what)
    return next((x for x in c.get("pending_choices") or [] if w and len(w & _words(x["what"])) >= max(1, (min(len(w), len(_words(x["what"]))) + 1) // 2)), None)


def _sort(c):
    of(c).sort(key=lambda x: -x["score"])


def add(c, world, what, kind=None, why="", from_id=None):
    """A new one, at 0. With the list full it takes the place of the one at the bottom. Returns it (or the one that was there already)."""
    what = str(what or "").strip().rstrip(".")[:90]
    if not able(c) or len(what) < 4:
        return None
    have = like(c, what)
    if have:
        return have
    if any(_words(what) == _words(m["what"]) for m in c.get("choices_made") or []):
        return None                                       # decided already
    L = of(c)
    while len(L) >= int(rules(world)["most"]):
        L.pop()
    x = {"id": f"ch_{uuid.uuid4().hex[:6]}", "what": what, "kind": kind if kind in KINDS else "lifestyle", "why": str(why or "")[:140],
         "from": from_id, "score": 0.0, "since": world.get("tick", 0), "lists": [], "log": []}
    L.append(x)
    return x


def move(c, world, x, by, why):
    """More or less likely. What there is no room for under the total is taken from the others."""
    total, others = float(rules(world)["score_total"]), [y for y in of(c) if y is not x]
    was = x["score"]
    x["score"] = max(0.0, min(total, was + by))
    over = x["score"] + sum(y["score"] for y in others) - total
    if over > 0:
        rest = sum(y["score"] for y in others)
        for y in others:
            y["score"] = round(max(0.0, y["score"] - over * y["score"] / rest), 1)
    x["score"] = round(x["score"], 1)
    x["log"] = x["log"][-(LOG_KEPT - 1):] + [{"tick": world.get("tick", 0), "by": round(x["score"] - was, 1), "why": str(why)[:120]}]
    _sort(c)


# ── conversations ─────────────────────────────────────────────────────────────────────────────────────────────────────

def for_reader(world, participants):
    chars = world.get("characters") or {}
    return [{"id": x["id"], "whose": chars[p].get("name"), "what": x["what"]} for p in participants if p in chars
            for x in chars[p].get("pending_choices") or []]


def _weight(c, other):
    """What the opinion of someone they think the world of counts for: up to half as much again; of someone they don't, down to half."""
    from social.standing import score
    return 1 + max(-1, min(1, score(c, other["id"]) / 100)) / 2


def after_reading(world, entry, tags):
    """systems/conversation_archive.py: what the reader found of larger decisions. A suggestion comes on the list; support and doubts
    from the others move it."""
    chars = world.get("characters") or {}
    ps = [chars[p] for p in entry.get("participants") or [] if p in chars]

    def who(nm):
        n = str(nm or "").strip().lower()
        return next((p for p in ps if n and n in (str(p.get("name")).lower(), _first(p).lower())), None)

    for t in (tags or {}).get("choices") or []:
        c = next((p for p in ps if get(p, t.get("same_as"))), None) or who(t.get("whose"))
        if not able(c):
            continue
        by = who(t.get("by"))
        x, known = get(c, t.get("same_as")) or like(c, t.get("what")), True
        if x is None:
            if t.get("opinion") == "against":
                continue                                  # talked out of it before it was a plan
            x, known = add(c, world, t.get("what"), t.get("kind"), f"{_first(by)} suggested it" if by and by is not c else "came up in a conversation",
                           by["id"] if by else None), False
        if x and known and by and by is not c and t.get("opinion") in ("for", "against"):
            r = rules(world)["support" if t["opinion"] == "for" else "against"]
            move(c, world, x, r * _weight(c, by), f"{_first(by)} is {t['opinion']} it")


# ── looking into it ───────────────────────────────────────────────────────────────────────────────────────────────────

def pick_for_research(c, world, wanted=None, rng=random):
    """Researching online: one of them, at random, to weigh up. With something else to look up, only now and then."""
    L = c.get("pending_choices") or []
    if not L or (wanted and rng.random() * 100 >= rules(world)["research_chance"]):
        return None
    return rng.choice(L)


def _about(c, world):
    from systems.life_plans import active
    from systems.meters import section
    h = (world.get("households") or {}).get(c.get("household_id")) or {}
    T, job = section(world, "belief_templates"), c.get("job")
    bits = [f"{c.get('name')}, {c.get('age')}", f"works as {job.get('title') or job.get('name')}" if isinstance(job, dict) and (job.get("title") or job.get("name"))
            else "no job" if (c.get("age") or 0) >= 18 else "at school",
            "traits: " + ", ".join(str(t).replace("_", " ") for t in (c.get("traits") or [])[:8]),
            "into: " + ", ".join(str(t).replace("_", " ") for t in (c.get("hobbies") or [])[:5]),
            "lives with: " + (", ".join(_first((world.get("characters") or {}).get(m)) for m in h.get("members") or [] if m != c["id"]) or "nobody"),
            "believes in: " + ", ".join((T.get(b) or {}).get("name", b) for b in c.get("held_beliefs") or [])]
    if h.get("beds_short"):
        bits.append("the home is short of beds")
    if h and active(h):
        bits.append("the household already plans: " + ", ".join(p["title"] for p in active(h)))
    w = [str((x.get("subject") or {}).get("label")) for x in (c.get("worry_cases") or {}).values() if x.get("status") == "active"]
    if w:
        bits.append("worries: " + ", ".join(w[:4]))
    return "; ".join(b for b in bits if not b.endswith(": "))


def researched(data, world, rng=random):
    """The research is done: whether it leaves them keener is chance; the list of pros and cons is written for them."""
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    cid = c.pop("_weighing", None) if c and (data or {}).get("activity_type") == "computer_wiki_research" else None
    x = get(c, cid) if cid else None
    if not x:
        return
    r = rules(world)
    lifted = rng.random() * 100 < r["research_lift_chance"]
    x["lists"] = x["lists"][-2:] + [{"tick": world.get("tick", 0), "pros": [], "cons": [], "lifted": lifted}]
    if lifted:
        move(c, world, x, r["research_lift"], "looked into it, and it seems a good idea")
    else:
        move(c, world, x, 0, "looked into it, and is none the surer")
    _ask(world, c, "proscons", {"choice": x["id"], "tick": world.get("tick", 0)})


def _ask(world, c, key, payload):
    from core import scheduler
    scheduler.schedule_in(world, f"{OWNER}:{c['id']}", key, 5, dict(payload, tries=0))


def _answer(world, entry):
    """The AI's lists and ideas come back here."""
    from core import scheduler
    from systems import bg_llm
    from llm import choices as AI
    key, d = entry.get("key"), dict(entry.get("payload") or {})
    c = (world.get("characters") or {}).get(entry["owner"].split(":", 1)[1])
    if key not in ("proscons", "idea") or not able(c) or d.get("tries", 0) >= 60:
        return
    x = get(c, d.get("choice")) if key == "proscons" else None
    if key == "proscons" and not x:
        return
    k = f"choice:{c['id']}:{key}:{d.get('tick')}"
    ready, got = bg_llm.take(k)
    if not ready or not got:
        if not bg_llm.is_pending(k):
            req = {"about": _about(c, world), "name": _first(c), "what": x["what"] if x else None,
                   "not": [y["what"] for y in of(c)] + [m["what"] for m in c.get("choices_made") or []], "try": d.get("tries", 0)}
            bg_llm.submit(k, AI.pros_and_cons if x else AI.idea, req)
        scheduler.schedule_in(world, entry["owner"], key, 10, dict(d, tries=d.get("tries", 0) + 1))
        return
    if x:
        rec = next((r for r in x["lists"] if r["tick"] == d["tick"]), None)
        if rec:
            rec.update(pros=got["pros"], cons=got["cons"])
            from brain.memory import store_memory
            store_memory(c, f"I weighed it up: {x['what']}. For: {'; '.join(got['pros'])}. Against: {'; '.join(got['cons'])}."[:400], importance=0.4,
                         tags=["choice"], tick=world.get("tick", 0), source="internal")
    elif len(of(c)) < int(rules(world)["most"]):
        add(c, world, got["what"], got.get("kind"), got.get("why") or "came to think of it")


# ── the weekly look ───────────────────────────────────────────────────────────────────────────────────────────────────

def day(c, world, rng=random):
    """Once a week for each, at a random time of the day it falls on (core/spread.py)."""
    if not able(c):
        return
    now = world.get("tick", 0)
    if c.get("_choices_at") is None:                      # not everyone on the same day; something to think about from the start
        c["_choices_at"] = now - rng.randint(0, 6) * 86400
        if not of(c):
            _ask(world, c, "idea", {"tick": now})
        return
    if now - c["_choices_at"] < WEEK_S - 12 * 3600:
        return
    c["_choices_at"] = now
    throw, at = rng.random() * float(rules(world)["score_total"]), 0.0
    for x in list(of(c)):
        at += x["score"]
        if throw < at:
            decide(c, world, x)
            break
    if len(of(c)) < int(rules(world)["most"]):
        _ask(world, c, "idea", {"tick": now})


def decide(c, world, x):
    """They're going to do it."""
    c["pending_choices"] = [y for y in of(c) if y is not x]
    c["choices_made"] = (c.get("choices_made") or [])[-11:] + [{"tick": world.get("tick", 0), "what": x["what"], "kind": x["kind"], "score": x["score"]}]
    from brain.memory import store_memory
    store_memory(c, f"I've made up my mind: {x['what']}.", importance=0.8, tags=["choice", "decision"], tick=world.get("tick", 0), source="internal")
    from brain.intentions import add_intention
    from systems.conversation_motivation import raise_intention
    add_intention(c, {"type": "act_on_decision", "category": "achievement", "priority": 55, "source": OWNER, "reason": f"You've made up your mind: {x['what']}. Get it going."})
    raise_intention(c, world, "share_excitement", None, 0.85, "you've made a big decision", subject=x["what"])
    try:
        _get_going(c, world, x)
    except Exception as exc:                              # noqa: BLE001
        print(f"[pending_choices] {x['what']}: {exc!r}")
    from brain.cognition_scheduler import wake_character
    wake_character(c, world, "decision", {"line": f"You've made up your mind: {x['what']}."})


def _get_going(c, world, x):
    """What the simulation has a way of doing already."""
    grown = (c.get("age") or 0) >= 18
    if x["kind"] == "job" and grown and not c.get("retired"):
        c["job_searching"] = True
    elif x["kind"] in ("home", "purchase", "travel") and grown and c.get("household_id"):
        from systems.life_plans import raise_plan
        raise_plan(c, world, x["what"])
    elif x["kind"] == "project":
        from systems.projects import start
        start(world, c, x["what"], source="decision")


def prompt_line(c, world):
    out, now = [], world.get("tick", 0)
    made = [m for m in c.get("choices_made") or [] if now - m["tick"] < TOLD_FOR_S]
    if made:
        out.append("You have decided: " + "; ".join(m["what"] for m in made[-3:]) + ".")
    if c.get("pending_choices"):
        out.append("Bigger decisions you haven't made yet: " + "; ".join(
            x["what"] + (" (leaning toward it)" if x["score"] >= 40 else "") for x in c["pending_choices"])
            + ". You can ask people what they think, or look into it online (computer_wiki_research).")
    return " ".join(out) or None


from core import scheduler as _scheduler, spread as _spread   # noqa: E402
from core.event_bus import subscribe as _subscribe            # noqa: E402

_scheduler.register(OWNER, _answer)
_scheduler.register_daily(OWNER + "_daily", _spread.daily(OWNER + "_daily", day), at=0)
_subscribe("activity_finished", researched)
