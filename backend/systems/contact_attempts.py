"""
systems/contact_attempts.py -- trying to reach someone who doesn't answer (the user, 2026-12-15: "they keep sending
messages and leaving voicemails regarding the same thing in almost exactly the same words ... keep track of what they
already sent so they can say 'hey you there or what?' ... stop after a couple of attempts and try again if they haven't
responded within a few hours").

c["contact_attempts"][other_id] = {"n": unanswered tries this round, "first": tick, "last": tick, "medium": ...}

  allowed(world, a, b)   False after MAX_TRIES unanswered tries until RETRY_AFTER_S has passed since the last (a new
                         round starts then); the caller is told why
  note(world, a, b, m)   one more try; returns how many this round (1 = the first)
  answered(world, a, b)  b answered / replied / they talked: both sides' counts toward each other are cleared
  follow_up(a, b, n, m)  a short "you there?" line for the 2nd and later tries -- not the whole message again
"""

import random

MAX_TRIES = 3
RETRY_AFTER_S = 3 * 3600


def _rec(a, b_id):
    return (a.get("contact_attempts") or {}).get(b_id)


def unanswered(a, b_id):
    r = _rec(a, b_id)
    return int(r.get("n", 0)) if r else 0


def allowed(world, a, b, tell=True):
    r = _rec(a, b["id"])
    if not r or r.get("n", 0) < MAX_TRIES:
        return True
    now = world.get("tick", 0)
    if now - r.get("last", now) >= RETRY_AFTER_S:
        r["n"] = 0                                         # a few hours on: worth another go
        r["first"] = now
        return True
    if tell:
        from brain.cognition_scheduler import wake_character
        mins = max(1, int((RETRY_AFTER_S - (now - r.get("last", now))) // 60))
        who = b.get("first_name") or b.get("name") or "them"
        wake_character(a, world, "cant_talk", {"line": (
            f"You've already tried {who} {r['n']} times without an answer (calls, texts, voicemails). Leave it for now "
            f"-- they'll see your messages; try again in about {mins // 60} h {mins % 60} min if they still haven't "
            f"got back to you.")})
    return False


def note(world, a, b, medium):
    now = world.get("tick", 0)
    book = a.setdefault("contact_attempts", {})
    r = book.get(b["id"])
    if not r or now - r.get("last", now) >= RETRY_AFTER_S:
        r = book[b["id"]] = {"n": 0, "first": now}
    r["n"] = r.get("n", 0) + 1
    r["last"] = now
    r["medium"] = medium
    if len(book) > 30:
        for k in sorted(book, key=lambda k: book[k].get("last", 0))[:10]:
            book.pop(k, None)
    return r["n"]


def got_reply(world, from_id, to_id):
    """from_id wrote / spoke to to_id: whatever to_id was trying to reach them about has been answered."""
    c = (world.get("characters") or {}).get(to_id)
    if c and (c.get("contact_attempts") or {}).get(from_id):
        c["contact_attempts"].pop(from_id, None)


def answered(world, a_id, b_id):
    chars = world.get("characters") or {}
    for x, y in ((a_id, b_id), (b_id, a_id)):
        c = chars.get(x)
        if c and (c.get("contact_attempts") or {}).get(y):
            c["contact_attempts"].pop(y, None)


_CALL_FOLLOW = ["Hey {b}, it's me again. You there? Call me back.",
                "{b}, it's {a} again -- did you get my message? Call me when you can.",
                "Me again. Give me a call when you get this, {b}.",
                "Hello? {b}, just trying you again. Call me back."]
_TEXT_FOLLOW = ["Hey, you there?", "{b}? Did you see my message?", "Hello?? Text me back when you can.",
                "You around?", "Ping -- get back to me when you see this."]


def follow_up(a, b, n, medium):
    first = lambda c: str(c.get("first_name") or c.get("name") or "").split(" ")[0]   # noqa: E731
    pool = _TEXT_FOLLOW if medium == "text" else _CALL_FOLLOW
    line = pool[(n - 2) % len(pool)] if n >= 2 else random.choice(pool)
    return line.format(a=first(a), b=first(b))
