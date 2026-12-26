"""
systems/conversation_threads.py -- what two people were talking about, and where it got to.

A thread is one ongoing subject between a pair, carried from conversation to conversation, so a later talk can pick it
up without being told to (design doc, "Conversational threads"):

    Monday    Anna: "They're considering promoting me."        John: "That's great!"            introduced
    Tuesday   John: "Any news about that promotion?"           Anna: "Not yet. I'm nervous."     ongoing
    Friday    John: "So, did you get it?"                      Anna: "YES!"                      resolved

    world["threads"]["<a>|<b>"] = [{
        "id", "subject", "topic" (a registry topic id or None), "whose" (whose matter it is: a char id or None),
        "state": introduced | ongoing | awaiting_response | developing | resolved | abandoned | forgotten,
        "weight" (0-1: how much it matters), "open_question": {"asked_by": id, "question": str} | None,
        "since_tick", "updated_tick", "last_conv", "keywords": [..]
    }]

How a thread moves:
  - the AI that reads a finished conversation (llm/conversation_tags.py) says which threads it opened, followed up or
    closed, and what state each is in now -> apply_reading();
  - something new happens to the person it belongs to (a memory on the same topic or with its words, written after
    the thread was last talked about) -> developing (refresh());
  - left alone, it fades: unfinished ones are abandoned, then forgotten -- slower when it mattered (refresh()).

What it changes: an open question or news not yet shared raises an intention toward that person
(systems/conversation_motivation.py), live threads are topics they come back to (systems/conversation_topics.py), and
the script writer is told where each one got to (llm/talk_script.py).
"""

import re
import uuid

from core import scheduler

STATES = ("introduced", "ongoing", "awaiting_response", "developing", "resolved", "abandoned", "forgotten")
LIVE = ("introduced", "ongoing", "awaiting_response", "developing")
READER_STATES = ("introduced", "ongoing", "awaiting_response", "resolved", "abandoned")
PER_PAIR = 12
DAY = 86400
# days untouched before a live thread is abandoned / a closed one forgotten; x (1 + 2 * weight)
FADE_DAYS = {"introduced": 3, "ongoing": 5, "awaiting_response": 4, "developing": 6, "resolved": 3, "abandoned": 4}
DROP_FORGOTTEN_DAYS = 14
REFRESH_S = 1800
_STOP = {"the", "and", "with", "about", "that", "this", "their", "they", "them", "from", "have", "been", "into", "what",
         "when", "your", "some", "more", "still", "just", "over", "after", "before", "again", "getting", "going"}


def _tick(world):
    return int(world.get("tick", 0) or 0)


def key(a_id, b_id):
    return "|".join(sorted((str(a_id), str(b_id))))


def _store(world):
    return world.setdefault("threads", {})


def words(text):
    return sorted({w for w in re.findall(r"[a-z]{4,}", str(text or "").lower()) if w not in _STOP})


def between(world, a_id, b_id, states=LIVE):
    """The pair's threads in those states, the ones that matter and were touched lately first."""
    out = [t for t in (world.get("threads") or {}).get(key(a_id, b_id)) or [] if not states or t.get("state") in states]
    return sorted(out, key=lambda t: (-(t.get("weight") or 0), -(t.get("updated_tick") or 0)))


def of(world, char_id, states=LIVE):
    """(other_id, thread) for every thread char_id is part of."""
    cid = str(char_id)
    for k, threads in (world.get("threads") or {}).items():
        a, _, b = k.partition("|")
        if cid not in (a, b):
            continue
        other = b if a == cid else a
        for t in threads:
            if not states or t.get("state") in states:
                yield other, t


def get(world, a_id, b_id, thread_id):
    return next((t for t in (world.get("threads") or {}).get(key(a_id, b_id)) or [] if t.get("id") == thread_id), None)


def _similar(t, subject):
    """The same subject in other words: most of the shorter one's words are in the other."""
    a, b = set(words(t.get("subject"))), set(words(subject))
    if not a or not b:
        return False
    return len(a & b) >= max(1, min(len(a), len(b)) * 0.6)


def open_thread(world, a_id, b_id, subject, whose=None, topic=None, weight=0.4, state="introduced",
                open_question=None, conv_id=None):
    """A new thread, or the one already there on the same subject."""
    threads = _store(world).setdefault(key(a_id, b_id), [])
    now = _tick(world)
    same = next((t for t in threads if t.get("state") != "forgotten" and _similar(t, subject)), None)
    if same:
        return update(world, same, state=None if state == "introduced" else state, weight=weight,
                      open_question=open_question, conv_id=conv_id)
    t = {"id": f"th_{uuid.uuid4().hex[:8]}", "subject": str(subject)[:90], "topic": topic, "whose": whose,
         "state": state if state in STATES else "introduced", "weight": round(max(0.0, min(1.0, float(weight))), 2),
         "open_question": open_question, "since_tick": now, "updated_tick": now, "last_conv": conv_id,
         "keywords": words(subject)[:6], "history": [{"tick": now, "state": state}]}
    threads.append(t)
    if len(threads) > PER_PAIR:                       # the least important, longest untouched goes
        threads.sort(key=lambda x: (x.get("state") in LIVE, x.get("weight") or 0, x.get("updated_tick") or 0))
        del threads[:len(threads) - PER_PAIR]
    return t


def update(world, t, state=None, weight=None, open_question=None, conv_id=None, note=None):
    now = _tick(world)
    if state and state in STATES and state != t.get("state"):
        t["state"] = state
        t.setdefault("history", []).append({"tick": now, "state": state, **({"note": note} if note else {})})
        del t["history"][:-8]
    if weight is not None:
        t["weight"] = round(max(t.get("weight") or 0, min(1.0, float(weight))), 2)
    if state in ("resolved", "abandoned"):
        t["open_question"] = None
    elif open_question is not None:
        t["open_question"] = open_question or None
    if conv_id:
        t["last_conv"] = conv_id
    t["updated_tick"] = now
    return t


# ── from the AI's reading of a finished conversation ──────────────────────────────────────────────────────────────────

def for_reader(world, participants):
    """What the reader is told is already open between them (so it can say "same_as")."""
    out = []
    ps = list(participants)
    for i, a in enumerate(ps):
        for b in ps[i + 1:]:
            names = {c: (world.get("characters") or {}).get(c, {}).get("name") for c in (a, b)}
            for t in between(world, a, b):
                out.append({"id": t["id"], "subject": t["subject"], "state": t["state"],
                            "whose": names.get(t.get("whose")) if t.get("whose") else None})
    return out[:8]


def apply_reading(world, entry, tags):
    """The reader's thread list for this conversation -> the pair's threads. Returns the threads touched."""
    items = (tags or {}).get("threads") or []
    ps = entry.get("participants") or []
    if len(ps) < 2 or not items:
        return []
    by_name = {}
    for pid, nm in (entry.get("names") or {}).items():
        if nm:
            by_name[nm.lower()] = pid
            by_name[nm.split(" ")[0].lower()] = pid
    a, b = ps[0], ps[1]
    topic = ((entry.get("plan") or {}).get("topic") or {}).get("id")
    touched = []
    for it in items[:4]:
        whose = by_name.get(str(it.get("whose") or "").lower())
        q = it.get("open_question")
        oq = None
        if isinstance(q, dict) and q.get("question"):
            asker = by_name.get(str(q.get("asked_by") or "").lower())
            oq = {"asked_by": asker or (b if whose == a else a), "question": str(q["question"])[:120]}
        state = it.get("state") if it.get("state") in READER_STATES else "ongoing"
        if state == "awaiting_response" and not oq:
            oq = {"asked_by": b if whose == a else a, "question": f"how {it.get('subject')} turns out"}
        t = get(world, a, b, it.get("same_as")) if it.get("same_as") else None
        if t:
            if state == "introduced":
                state = "ongoing"
            update(world, t, state=state, weight=it.get("weight"), open_question=oq, conv_id=entry.get("id"))
            if whose and not t.get("whose"):
                t["whose"] = whose
        else:
            if state in ("resolved", "abandoned") and not it.get("subject"):
                continue
            t = open_thread(world, a, b, it.get("subject") or "", whose=whose,
                            topic=it.get("topic") or (topic if len(items) == 1 else None),
                            weight=it.get("weight") if it.get("weight") is not None else 0.4, state=state,
                            open_question=oq, conv_id=entry.get("id"))
        touched.append(t["id"])
    return touched


# ── fading, and news since ────────────────────────────────────────────────────────────────────────────────────────────

def _news_since(c, t):
    """A memory of theirs about the thread's subject, written after it was last talked about."""
    since = t.get("updated_tick") or 0
    kws = set(t.get("keywords") or [])
    for m in reversed(c.get("memories") or []):
        tick = m.get("tick") or m.get("created_tick") or 0
        if tick <= since:
            break
        if m.get("conv_id"):
            continue                                  # what was said in a conversation isn't news
        text = str(m.get("text") or m.get("content") or "")
        hits = len(kws & set(words(text)))
        on_topic = bool(t.get("topic")) and t["topic"] in (m.get("topics") or [])
        if kws and hits >= (1 if on_topic or len(kws) <= 2 else 2):
            return m
    return None


def refresh(world):
    now = _tick(world)
    chars = world.get("characters") or {}
    store = world.get("threads") or {}
    for k in list(store):
        keep = []
        for t in store[k]:
            age = (now - (t.get("updated_tick") or 0)) / DAY
            st = t.get("state")
            if st == "forgotten":
                if age < DROP_FORGOTTEN_DAYS:
                    keep.append(t)
                continue
            if st in LIVE and st != "developing" and t.get("whose") in chars:
                m = _news_since(chars[t["whose"]], t)
                if m:
                    news = str(m.get("text") or m.get("content") or "")
                    t["news"] = news[:140]
                    t["news_good"] = float(m.get("emotional_impact") or 0) > 0     # neutral isn't good news
                    update(world, t, state="developing", note=news[:80])
                    keep.append(t)
                    continue
            life = FADE_DAYS.get(st, 4) * (1 + 2 * float(t.get("weight") or 0))
            if age >= life:
                update(world, t, state="abandoned" if st in LIVE else "forgotten")
                t["updated_tick"] = now - int(age * DAY) + int(life * DAY)    # fading doesn't count as being talked about
            keep.append(t)
        if keep:
            store[k] = keep
        else:
            store.pop(k, None)


def _job(world, timer=None):
    try:
        refresh(world)
    except Exception as exc:                          # noqa: BLE001
        print(f"[threads] {exc!r}")


scheduler.register_recurring("conversation_threads", _job, REFRESH_S, 300)


# ── what a conversation is told ───────────────────────────────────────────────────────────────────────────────────────

_STATE_WORDS = {"introduced": "mentioned once", "ongoing": "they've talked about it before",
                "awaiting_response": "left open", "developing": "something new happened since"}


def brief(world, a, b):
    """Lines for the script writer: where their live threads got to."""
    out = []
    names = {a["id"]: str(a.get("name") or "").split(" ")[0], b["id"]: str(b.get("name") or "").split(" ")[0]}
    for t in between(world, a["id"], b["id"])[:3]:
        whose = f"{names.get(t.get('whose'))}'s " if t.get("whose") in names \
            and names.get(t.get("whose")).lower() not in t["subject"].lower() else ""
        line = f"{whose}{t['subject']} -- {_STATE_WORDS.get(t['state'], t['state'])}"
        q = t.get("open_question") or {}
        if t["state"] == "awaiting_response" and q.get("asked_by") in names:
            line += f" ({names[q['asked_by']]} still wants to know {q.get('question')})"
        if t["state"] == "developing" and t.get("news") and t.get("whose") in names:
            line += f" ({names[t['whose']]} hasn't told {names[b['id'] if t['whose'] == a['id'] else a['id']]} yet)"
        out.append(line)
    return out
