"""
systems/mind_review.py -- the director's verdicts on what is in a character's mind: their intentions, what they want
to talk about with whom (conversation intentions), and their memories. The inspector's Review tab (frontend/src/
reviewTab.js) through api/mind_review.py.

Why (Karl-Johan, 2026-12-27): "mark a choice as unwanted, either because of flawed logic or inconsistency with their
characteristics ... invalidating (which also removes it) but is still kept somewhere for AI to learn from this".

    c["mind_reviews"] = [{id, kind: "intention" | "topic" | "memory", key, label, verdict: "approve" | "disapprove",
                          reason (REASONS), comment, better, ranking: [labels, the preferred first], options: [what there
                          was to choose from, as it stood], why: [the trace shown], snapshot: [what was removed],
                          tick, used, undone, bias: {"intention"|"topic": {type: points}}}]
    c["mind_blocks"]  = [{id, review_id, kind, ...what it matches, circumstances (ids; none: always), hits, last}]
    c["mind_bias"]    = {"intention": {type: points}, "topic": {conversation intention: points}}

"Teach all sims" (teach_all): the same three, for everyone, are in

    world["mind_shared"] = {"mind_blocks": [...], "mind_bias": {...}, "lessons": [{id, review_id, text, from, tick}]}

  -- the block, the ranking and the guideline then count for every character. Without it (as it is unless the director
  ticks it) they stay with this one. A "broken_logic"
  verdict is never taught. Verdicts on conversations and single lines: systems/conversation_review.py.

What a verdict does
  disapprove   it goes, now. Whether it may come back is the director's to say, and nothing runs out by itself:
               when="circumstances"  not while the ticked circumstances hold (systems/circumstances.py); with none ticked
                                     it's only gone this once
               when="never"          not at all, until undone
  ways         an intention that comes from a need which can be met in several ways (systems/need_ways.py: a creative
               outlet, exercise, food...): the need and the intention stay, only those ways of meeting it don't count for
               them -- never, or in the circumstances.
               (a memory: scope "one", "similar" or "tag"). A body need or a health matter goes but is never kept
               away: it's real, and comes back while it lasts. What was removed is in the review; undo() puts it back.
  ranking      the options in the order the director would rather: each one's kind is worth a little more or less to
               this character from now on (brain/situations/scoring.py, conversation_motivation.for_partner).
  guideline    what the director wrote (why, when not, what would be better) is told to the character from then on
               (lesson_lines): c["mind_lessons"], or everyone's with teach_all.
  reason       "broken_logic" is a fault in the simulation, not in the character: it goes on the bug list (bugs()) with
               where in the code it came from, and nobody is told anything.
"""

import copy
import re
import sys
import uuid

KEPT = 300
TEXT_MAX = 1000
KINDS = ("intention", "topic", "memory")
VERDICTS = ("approve", "disapprove")
REASONS = {
    "broken_logic": "Broken logic (a bug)",
    "out_of_character": "Out of character",
    "contradicts": "Contradicts what they've lived",
    "repetitive": "Repetitive",
    "badly_worded": "Badly worded",
}
WHENS = ("circumstances", "never")
HIT_EVERY_S = 600                          # the same want, raised again every tick, counts as kept away once in a while
NOT_BLOCKED = {"survival", "health"}       # intention categories: removed, never kept away, never ranked down
BIAS_STEP = 4                              # points per place moved in the ranking
BIAS_MAX_MOVE = 8
BIAS_CAP = 24
SIMILAR = 0.6                              # share of the words two memories have in common to be "alike"
MEMORY_SCOPES = ("one", "similar", "tag")
GROWN_UP_TOPICS = {"flirt", "relationship_talk"}


# ── what everyone shares ──────────────────────────────────────────────────────────────────────────────────────────────

LESSONS_KEPT = 60
LESSONS_TOLD = 10
LESSON_MAX = 260
_SHARED = {}                                              # the running world's; use_world() points it there
_WORLD = {}


def shared(world):
    from core.records import record
    return record(world, "mind_shared", mind_blocks=[], mind_bias={}, lessons=[])


def use_world(world):
    """add_intention() and store_memory() don't know the world: every tick, and every verdict, says which it is."""
    global _SHARED, _WORLD
    _SHARED, _WORLD = world.get("mind_shared") or {}, world


def enforce(world):
    """Every tick (sim_loop.py): use_world(), and a want already in someone's mind goes when it's ruled out as things
    are now -- raised by day, and not to be had at night."""
    use_world(world)
    everyone = any(b["kind"] == "intention" for b in _SHARED.get("mind_blocks") or [])
    for c in (world.get("characters") or {}).values():
        if c.get("active_intentions") and (everyone or c.get("mind_blocks")):
            keep = [i for i in c["active_intentions"] if not blocks_intention(c, i, world.get("tick", 0))]
            if len(keep) < len(c["active_intentions"]):
                c["active_intentions"] = keep


def add_lesson(holder, world, review_id, text, who):
    """holder: shared(world), or one character. Returns the lesson."""
    key = "lessons" if holder is world.get("mind_shared") else "mind_lessons"
    le = {"id": f"ml_{uuid.uuid4().hex[:8]}", "review_id": review_id, "text": str(text).strip()[:LESSON_MAX], "from": who,
          "tick": world.get("tick", 0)}
    lst = holder.setdefault(key, [])
    lst.append(le)
    del lst[:-LESSONS_KEPT]
    return le


def lessons_for(c, world):
    """The guidelines c goes by: everyone's, then their own. Newest last."""
    return list((world.get("mind_shared") or {}).get("lessons") or [])[-LESSONS_TOLD:] + \
        list((c or {}).get("mind_lessons") or [])[-LESSONS_TOLD:]


def lesson_lines(c, world):
    """For their prompt (brain/context_builder.py)."""
    ls = lessons_for(c, world)
    return ["Keep to these (they come from things that went wrong before):\n" + "\n".join(f"- {x['text']}" for x in ls)] if ls else []


# ── where something came from ─────────────────────────────────────────────────────────────────────────────────────────

def raised_from(depth=2):
    """"systems/worries.py:120 raise_worry" -- the code that called the function that calls this."""
    try:
        f = sys._getframe(depth)
        parts = f.f_code.co_filename.replace("\\", "/").split("/")
        return f"{'/'.join(parts[-2:])}:{f.f_lineno} {f.f_code.co_name}"
    except Exception:                                     # noqa: BLE001
        return None


# ── keys and labels ───────────────────────────────────────────────────────────────────────────────────────────────────

def _words(t):
    return str(t or "").replace("_", " ").replace("expectation:", "").strip()


def _name(world, cid):
    o = (world.get("characters") or {}).get(cid) or {}
    return o.get("name") or _words(cid)


def intention_key(i):
    return f"{i.get('type')}|{i.get('target_id') or ''}"


def topic_key(i):
    return f"{i.get('intention')}|{i.get('target_id') or ''}"


def intention_label(i, world):
    who = f" -- {_name(world, i['target_id'])}" if i.get("target_id") else ""
    return _words(i.get("type")) + who


def topic_label(i, world):
    who = _name(world, i["target_id"]) if i.get("target_id") else "anyone"
    about = f" about {i['subject']}" if i.get("subject") else ""
    return f"{_words(i.get('intention'))} with {who}{about}"


def _find(c, kind, key):
    if kind == "intention":
        return next((i for i in c.get("active_intentions") or [] if intention_key(i) == key), None)
    if kind == "topic":
        return next((i for i in c.get("social_intentions") or [] if topic_key(i) == key), None)
    for lst in ("memories", "long_term_memory"):
        m = next((m for m in c.get(lst) or [] if isinstance(m, dict) and m.get("id") == key), None)
        if m:
            return m
    return None


def label_of(kind, item, world):
    return {"intention": lambda: intention_label(item, world), "topic": lambda: topic_label(item, world),
            "memory": lambda: str(item.get("text") or "")[:300]}[kind]()


# ── why it's there ────────────────────────────────────────────────────────────────────────────────────────────────────

SCORE_NAMES = {"urgency": "how urgent", "relevance": "how relevant now", "persistence": "how long it has waited",
               "novelty": "not done lately", "event_significance": "something just happened",
               "relationship_significance": "who it's about", "trait_affinity": "their traits",
               "cooldown_penalty": "done recently (minus)", "director": "your rankings"}


def _scores(c, world, i):
    try:
        from brain.situations.scoring import score_situation
        from brain.situations.selector import situation_id
        return score_situation(i, situation_id(i), c, world, world.get("tick", 0))
    except Exception:                                     # noqa: BLE001
        return float(i.get("priority") or 0), {}


def _memories_about(c, needle, n=3):
    needle = str(needle or "").strip().lower()
    if len(needle) < 3:
        return []
    out = []
    for m in reversed(c.get("memories") or []):
        if m.get("kind") != "debug_event" and needle in str(m.get("text") or "").lower():
            out.append({"id": m.get("id"), "text": str(m["text"])[:200], "tick": m.get("tick")})
            if len(out) >= n:
                break
    return out


def _plan_for(c, itype):
    """The last plan that was tried for this intention: its trace starts with "<type> (<reason>)"."""
    for p in reversed(c.get("plan_log") or []):
        first = (p.get("trace") or [{}])[0]
        if str(first.get("why") or "").split(" ")[0] == itype:
            return p
    return None


def why_intention(c, world, i, breakdown=None):
    tick = world.get("tick", 0)
    out = []
    if i.get("reason"):
        out.append({"k": "Because", "v": _words(i["reason"])})
    if i.get("created_at") is not None:
        out.append({"k": "Since", "tick": i["created_at"], "v": f"{max(0, tick - i['created_at']) // 60} min ago"})
    if i.get("missed_count"):
        out.append({"k": "Missed", "v": f"{i['missed_count']} times"})
    bd = _scores(c, world, i)[1] if breakdown is None else breakdown
    parts = [f"{SCORE_NAMES[k]} {bd[k]:.0f}" for k in SCORE_NAMES if abs(bd.get(k) or 0) >= 1]
    if parts:
        out.append({"k": "Weighed", "v": ", ".join(parts)})
    p = _plan_for(c, i.get("type"))
    if p:
        out.append({"k": "Last try", "tick": p.get("ended"),
                    "v": f"{p.get('status')}" + (f": {p['why']}" if p.get("why") else "")
                         + (f" (tried {', '.join(_words(t) for t in p['tried'])})" if p.get("tried") else "")})
    if i.get("target_id"):
        first = _name(world, i["target_id"]).split(" ")[0]
        for m in _memories_about(c, first):
            out.append({"k": f"Remembers about {first}", "v": m["text"], "tick": m["tick"], "memory": m["id"]})
    if i.get("_from"):
        out.append({"k": "Code", "v": i["_from"]})
    return out


def why_topic(c, world, i):
    out = []
    if i.get("reason"):
        out.append({"k": "Because", "v": i["reason"]})
    if i.get("topic"):
        out.append({"k": "Topic", "v": _words(str(i["topic"]).replace(".", ": "))})
    if i.get("since_tick") is not None:
        out.append({"k": "Since", "tick": i["since_tick"], "v": f"{max(0, world.get('tick', 0) - i['since_tick']) // 60} min ago"})
    b = ((c.get("mind_bias") or {}).get("topic") or {}).get(i.get("intention"))
    if b:
        out.append({"k": "Your rankings", "v": f"{b:+d}"})
    for m in _memories_about(c, i.get("subject")):
        out.append({"k": "Probably from the memory", "v": m["text"], "tick": m["tick"], "memory": m["id"]})
    if i.get("_from"):
        out.append({"k": "Code", "v": i["_from"]})
    return out


def why_memory(c, world, m):
    out = [{"k": "Kind", "v": _words(m.get("kind") or "summary")}]
    if m.get("tags"):
        out.append({"k": "Tags", "v": ", ".join(_words(t) for t in m["tags"][:8])})
    if m.get("source"):
        out.append({"k": "Source", "v": _words(m["source"])})
    if m.get("importance") is not None:
        out.append({"k": "Importance", "v": f"{float(m['importance']):.2f}"})
    if m.get("_from"):
        out.append({"k": "Code", "v": m["_from"]})
    return out


# ── what else there was ───────────────────────────────────────────────────────────────────────────────────────────────

def _may_talk_of(c, other, intention):
    """Grown-up subjects are for two adults: never offered as the better option otherwise."""
    if intention not in GROWN_UP_TOPICS:
        return True
    return all(p and (p.get("age") or 0) >= 18 for p in (c, other))


def options_for(c, world, kind, key):
    """What was on the table beside this, strongest first: [{key, label, score}] (the item itself among them)."""
    if kind == "intention":
        rows = [(i, _scores(c, world, i)[0]) for i in c.get("active_intentions") or []]
        rows.sort(key=lambda r: -r[1])
        return [{"key": intention_key(i), "label": intention_label(i, world), "score": round(s, 1)} for i, s in rows]
    if kind == "topic":
        it = _find(c, kind, key) or {}
        tid = it.get("target_id")
        rows = sorted(c.get("social_intentions") or [], key=lambda i: -(i.get("strength") or 0))
        out = [{"key": topic_key(i), "label": topic_label(i, world), "score": round((i.get("strength") or 0) * 100)} for i in rows]
        have = {o["key"] for o in out}
        from systems.conversation_motivation import _spec
        from systems import conversation_registry as REG
        other = (world.get("characters") or {}).get(tid)
        for name in REG.intentions():
            k = f"{name}|{tid or ''}"
            spec = _spec(name) or {}
            if k in have or not _may_talk_of(c, other, name) or (spec.get("min_age") and (c.get("age") or 99) < spec["min_age"]):
                continue
            out.append({"key": k, "label": topic_label({"intention": name, "target_id": tid}, world), "score": 0, "new": True})
        return out
    return []


# ── keeping things away ───────────────────────────────────────────────────────────────────────────────────────────────

def _blocks(c, kind, tick):
    return [b for b in (c.get("mind_blocks") or []) + (_SHARED.get("mind_blocks") or [])
            if b["kind"] == kind and _applies(b, c)]


def _applies(b, c):
    if not b.get("circumstances"):
        return True
    from systems.circumstances import all_hold
    return all_hold(b["circumstances"], c, _WORLD)


def _hit(b, what, tick):
    if b.get("last") and 0 <= tick - (b["last"].get("tick") or 0) < HIT_EVERY_S:
        return b
    b["hits"] = (b.get("hits") or 0) + 1
    b["last"] = {"tick": tick, "what": str(what)[:160]}
    return b


def blocks_intention(c, intention, tick):
    if not (c.get("mind_blocks") or _SHARED.get("mind_blocks")) or intention.get("category") in NOT_BLOCKED:
        return None
    k = intention_key(intention)
    b = next((b for b in _blocks(c, "intention", tick) if b["key"] == k), None)
    return _hit(b, k, tick) if b else None


def blocks_topic(c, intention, target_id, subject, tick, count=True):
    """count=False: only asking."""
    if not (c.get("mind_blocks") or _SHARED.get("mind_blocks")):
        return None
    k = f"{intention}|{target_id or ''}"
    subj = str(subject or "").strip().lower()

    def match(b):
        if b.get("any_target"):                           # whoever it's with, but only about that
            return b["key"].split("|")[0] == intention and b.get("subject") == subj
        return b["key"] == k and (not b.get("subject") or b["subject"] == subj)
    b = next((b for b in _blocks(c, "topic", tick) if match(b)), None)
    return (_hit(b, f"{k} {subject or ''}", tick) if count else b) if b else None


_WORD = re.compile(r"[a-zà-öø-ÿ']{3,}")


def _sig(text):
    return sorted(set(_WORD.findall(str(text or "").lower())))


def _alike(a, b):
    a, b = set(a), set(b)
    return bool(a and b) and len(a & b) / len(a | b) >= SIMILAR


def _memory_matches(b, mem):
    if b.get("scope") == "tag":
        return b.get("tag") in (mem.get("tags") or [])
    return b.get("mem_kind") == mem.get("kind") and _alike(b.get("words") or [], _sig(mem.get("text")))


def blocks_memory(c, mem):
    if not (c.get("mind_blocks") or _SHARED.get("mind_blocks")):
        return None
    b = next((b for b in _blocks(c, "memory", mem.get("tick") or 0) if _memory_matches(b, mem)), None)
    return _hit(b, mem.get("text"), mem.get("tick") or 0) if b else None


def memories_like(c, mem, scope="similar", tag=None):
    """The other memories a block of this scope would match."""
    b = _memory_block(mem, scope, tag)
    return [m for m in c.get("memories") or [] if m.get("id") != mem.get("id") and _memory_matches(b, m)] if b else []


def _memory_block(mem, scope, tag=None):
    if scope == "tag":
        return {"kind": "memory", "scope": "tag", "tag": tag} if tag in (mem.get("tags") or []) else None
    if scope == "similar" and len(_sig(mem.get("text"))) >= 2:
        return {"kind": "memory", "scope": "similar", "mem_kind": mem.get("kind"), "words": _sig(mem.get("text"))}
    return None


# ── rankings ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def bias(c, kind, name):
    """Their own and everyone's, together no more than BIAS_CAP."""
    n = sum(((h.get("mind_bias") or {}).get(kind) or {}).get(name) or 0 for h in (c, _SHARED))
    return max(-BIAS_CAP, min(BIAS_CAP, n))


def topic_weight(c, intention):
    """How much a conversation intention counts for them, from the director's rankings: 0.2 .. 1.8 (1 = as it was)."""
    return 1 + bias(c, "topic", intention) / 30


def _shift(c, kind, name, points):
    """c: a character, or shared(world). Returns the points really given (it's capped), so they can be taken back."""
    d = c.setdefault("mind_bias", {}).setdefault(kind, {})
    was = d.get(name) or 0
    now = max(-BIAS_CAP, min(BIAS_CAP, was + int(points)))
    if now:
        d[name] = now
    else:
        d.pop(name, None)
    return now - was


def _learn_ranking(c, kind, options, ranking, holder=None):
    """ranking: keys, the preferred first. Everything moved up is worth more, everything moved down less."""
    order = [o["key"] for o in options if o["key"] in ranking]
    cat = {intention_key(i): i.get("category") for i in c.get("active_intentions") or []} if kind == "intention" else {}
    given = {}
    for new, k in enumerate(ranking):
        if k not in order or cat.get(k) in NOT_BLOCKED:
            continue
        move = max(-BIAS_MAX_MOVE, min(BIAS_MAX_MOVE, (order.index(k) - new) * BIAS_STEP))
        if move:
            name = k.split("|")[0]
            given[name] = given.get(name, 0) + _shift(holder or c, kind, name, move)
    return {n: p for n, p in given.items() if p}


# ── the verdict ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _clean(v):
    return str(v or "").strip()[:TEXT_MAX]


def _remove_memories(c, ids):
    gone = []
    for lst in ("memories", "long_term_memory"):
        for m in [m for m in c.get(lst) or [] if isinstance(m, dict) and m.get("id") in ids]:
            gone.append({"list": lst, "item": copy.deepcopy(m)})
        if isinstance(c.get(lst), list):
            c[lst] = [m for m in c[lst] if not (isinstance(m, dict) and m.get("id") in ids)]
    for s in [s for s in c.get("notable_stories") or [] if s.get("source_memory_id") in ids]:   # nor told as a story
        gone.append({"list": "notable_stories", "item": copy.deepcopy(s)})
        c["notable_stories"].remove(s)
    return gone


def review(c, world, kind, key, verdict, reason=None, comment="", better="", ranking=None, scope="similar", tag=None,
           also_existing=False, teach_all=False, when="circumstances", circumstances=None, condition="", ways=None):
    """Give a verdict on something in c's mind. better: what would have fit them (free text; for a topic, the key of
    another option raises that one instead; for a memory, what they remember in its place). when, circumstances (ids),
    condition (the same in the director's own words: the character is told, the simulation can't check it): when an
    intention or a topic isn't wanted -- see the top of this file. Returns the review.
    ValueError on a bad argument, LookupError when it's not in their mind (any more)."""
    if kind not in KINDS or verdict not in VERDICTS:
        raise ValueError("unknown kind or verdict")
    if reason and reason not in REASONS:
        raise ValueError(f"unknown reason {reason!r}")
    if scope not in MEMORY_SCOPES:
        raise ValueError(f"unknown scope {scope!r}")
    from systems import circumstances as CI
    ways = list(dict.fromkeys(ways or [])) if kind == "intention" and verdict == "disapprove" else []
    circumstances = list(dict.fromkeys(circumstances or [])) if when == "circumstances" and kind != "memory" else []
    if when not in WHENS or not all(CI.known(x, world) for x in circumstances):
        raise ValueError("unknown circumstances")
    item = _find(c, kind, key)
    if item is None:
        raise LookupError("that's no longer in their mind")
    need = _need(c, world, item) if ways else None
    if ways:
        names = {w["id"]: w["label"] for w in (need or {}).get("ways") or []}
        if not need or not all(w in names for w in ways):
            raise ValueError("that isn't a way to meet this need")
        if when == "circumstances" and not circumstances:
            raise ValueError("choose at least one circumstance, or Always")
        out = {b["way"] for b in _blocks(c, "way", 0) if b.get("need") == need["id"] and not b.get("circumstances")}
        if when == "never" and not set(names) - set(ways) - out:
            raise ValueError("leave at least one way, or the need can never be met")
    tick = world.get("tick", 0)
    teach_all = bool(teach_all) and not (verdict == "disapprove" and reason == "broken_logic")
    holder = shared(world) if teach_all else c            # who the block, the ranking and the guideline are for
    use_world(world)
    options = options_for(c, world, kind, key)
    by_key = {o["key"]: o for o in options}
    ranking = [k for k in dict.fromkeys(ranking or []) if k in by_key]
    better = _clean(better)
    why = {"intention": why_intention, "topic": why_topic, "memory": why_memory}[kind](c, world, item)
    r = {"id": f"mr_{uuid.uuid4().hex[:8]}", "kind": kind, "key": key, "label": label_of(kind, item, world),
         "verdict": verdict, "reason": reason if verdict == "disapprove" else None, "comment": _clean(comment),
         "better": by_key[better]["label"] if better in by_key else better, "ranking": [by_key[k]["label"] for k in ranking],
         "options": options[:20], "why": why, "raised_from": item.get("_from"), "tick": tick, "used": False,
         "undone": False, "snapshot": [], "bias": {}, "added": [], "all": teach_all}
    if verdict == "disapprove" and kind != "memory":
        r.update(when=when, circumstances=circumstances, condition=_clean(condition) if when == "circumstances" else "",
                 not_when=CI.sentence(circumstances, world, "they"))
    lasting = when == "never" or bool(circumstances)
    broken = r["reason"] == "broken_logic"
    if len(ranking) > 1 and not broken:
        given = _learn_ranking(c, kind, options, ranking, holder)
        if given:
            r["bias"][kind] = given
    if ways:
        r.update(ways=[names[w] for w in ways], need=need["name"])
        for w in ways:
            holder.setdefault("mind_blocks", []).append(
                {"kind": "way", "need": need["id"], "way": w, "circumstances": circumstances, "hits": 0, "since": tick,
                 "id": f"mb_{uuid.uuid4().hex[:8]}", "review_id": r["id"], "label": f"{names[w]} (for {need['name']})"})
    elif verdict == "disapprove":
        block = None
        if kind == "intention":
            c["active_intentions"] = [i for i in c["active_intentions"] if i is not item]
            r["snapshot"].append({"list": "active_intentions", "item": copy.deepcopy(item)})
            if item.get("category") not in NOT_BLOCKED:
                block = {"kind": kind, "key": key, "circumstances": circumstances} if lasting else None
            else:
                r["comes_back"] = True                    # a real need: it returns while it lasts
        elif kind == "topic":
            from systems.conversation_motivation import drop, raise_intention
            r["snapshot"].append({"list": "social_intentions", "item": copy.deepcopy(item)})
            drop(c, item["intention"], item.get("target_id"))
            if lasting:
                block = {"kind": kind, "key": key, "subject": str(item.get("subject") or "").strip().lower(),
                         "circumstances": circumstances}
            if better in by_key and better != key:
                name, _, tid = better.partition("|")
                other = (world.get("characters") or {}).get(tid)
                if _may_talk_of(c, other, name) and _find(c, kind, better) is None:
                    got = raise_intention(c, world, name, tid or None, strength=item.get("strength") or 0.5,
                                          reason="you'd rather this than what you had in mind")
                    if got:
                        r["added"].append({"list": "social_intentions", "key": better})
        else:
            ids = {key}
            block = _memory_block(item, scope, tag)
            if also_existing and block:
                ids |= {m["id"] for m in memories_like(c, item, scope, tag)}
            r["snapshot"] = _remove_memories(c, ids)
        if block:
            block.update(id=f"mb_{uuid.uuid4().hex[:8]}", review_id=r["id"], label=r["label"][:160], hits=0, since=tick)
            holder.setdefault("mind_blocks", []).append(block)
            r["block_id"] = block["id"]
        if kind == "memory" and better:
            from brain.memory import store_memory
            m = store_memory(c, better, importance=item.get("importance_base") or item.get("importance") or 0.5,
                             tags=[t for t in item.get("tags") or [] if t != tag], kind=item.get("kind") or "memory",
                             tick=item.get("tick") or tick, people=list(item.get("people") or []), source="director",
                             _director=True)
            if m:
                r["added"].append({"list": "memories", "key": m["id"]})
    log = c.setdefault("mind_reviews", [])
    log.append(r)
    del log[:-KEPT]
    text = None if broken else _guideline(r, kind, item, world)
    if text:
        add_lesson(holder, world, r["id"], text, c.get("name"))
    return r


def _need(c, world, item):
    from systems.need_ways import need_of
    return need_of(item.get("type"), world, c)


def _ways_shown(c, world, item):
    """The ways to meet the need behind an intention, for the Review tab; out: ruled out already, always."""
    need = _need(c, world, item)
    if not need:
        return None
    out = {b["way"] for b in _blocks(c, "way", 0) if b.get("need") == need["id"] and not b.get("circumstances")}
    return {"name": need["name"], "ways": [dict(w, out=w["id"] in out) for w in need["ways"]]}


def _guideline(r, kind, item, world):
    """What the character is told, from the director's verdict: None when nothing was said."""
    from systems.circumstances import sentence
    what = {"intention": lambda: r["label"], "topic": lambda: r["label"],
            "memory": lambda: f'dwelling on "{r["label"][:90]}"'}[kind]()
    if r["verdict"] == "approve":
        return f"Good, more like this -- {what}: {r['comment']}" if r["comment"] else None
    when = ", and ".join(x for x in (sentence(r.get("circumstances"), world), r.get("condition")) if x)
    never = r.get("when") == "never"
    said = "; ".join(x for x in (r["comment"], f"better: {r['better']}" if r["better"] else "") if x)
    if not (when or never or said):
        return None
    if r.get("ways"):
        return (f"For {r['need']}, not this{f' when {when}' if when else ''}: {', '.join(r['ways']).lower()}"
                + (f" -- {said}" if said else "") + ". Find another way.")
    return (f"Never: {what}" if never else f"Not when {when}: {what}" if when else f"This was wrong: {what}") + (f" -- {said}" if said else "")


def undo(c, world, review_id):
    """Take a verdict back: what it removed returns, its block and its ranking go, and so does what it put there."""
    r = next((x for x in c.get("mind_reviews") or [] if x["id"] == review_id), None)
    if not r or r.get("undone"):
        return None
    holder = shared(world) if r.get("all") else c
    use_world(world)
    holder["mind_blocks"] = [b for b in holder.get("mind_blocks") or [] if b.get("review_id") != review_id]
    for h, k in ((shared(world), "lessons"), (c, "mind_lessons")):
        if h.get(k):
            h[k] = [x for x in h[k] if x.get("review_id") != review_id]
    if r["kind"] in ("line", "conversation"):
        from systems.conversation_review import put_back
        put_back(world, r)
    for a in r.get("added") or []:
        if a["list"] == "social_intentions":
            from systems.conversation_motivation import drop
            name, _, tid = a["key"].partition("|")
            drop(c, name, tid or None)
        else:
            _remove_memories(c, {a["key"]})
    for s in (r.get("snapshot") or []) if r["kind"] in KINDS else []:
        lst, item = c.setdefault(s["list"], []), copy.deepcopy(s["item"])
        same = {"active_intentions": lambda x: x.get("type") == item.get("type"),
                "social_intentions": lambda x: topic_key(x) == topic_key(item)}.get(s["list"], lambda x: x.get("id") == item.get("id"))
        if any(same(x) for x in lst):
            continue
        lst.append(item)
        if s["list"] in ("memories", "long_term_memory"):
            lst.sort(key=lambda m: m.get("tick") or 0)
    if any(s["list"] == "social_intentions" for s in r.get("snapshot") or []):
        from systems.conversation_motivation import _rank
        _rank(c)
    for kind, given in (r.get("bias") or {}).items():
        for name, p in given.items():
            _shift(holder, kind, name, -p)
    r["undone"] = True
    r["undone_tick"] = world.get("tick", 0)
    return r


# ── what is learned from them ─────────────────────────────────────────────────────────────────────────────────────────

def teaches(r):
    """Does it count as a note for their personal rules? Only a line of theirs: the other verdicts are guidelines in the
    director's own words already."""
    return r["kind"] == "line" and not r.get("undone")


def as_note(r):
    """The review as a director's note, the way systems/personal_rules.py reads those on lines of dialogue."""
    bits = [REASONS[r["reason"]].lower()] if r.get("reason") else []
    if r.get("comment"):
        bits.append(r["comment"])
    return {"id": r["id"], "lead": "They said", "utterance": r["label"],
            "verdict": "dislike" if r["verdict"] == "disapprove" else "like", "comment": "; ".join(bits),
            "suggestion": r.get("better") or "", "used": bool(r.get("used"))}


def notes(c):
    return [as_note(r) for r in c.get("mind_reviews") or [] if teaches(r)]


def bugs(world):
    """Every "broken logic" verdict, everyone's, newest first: what, why it was there, and the code it came from."""
    out = [dict(r, char_id=c.get("id"), name=c.get("name")) for c in (world.get("characters") or {}).values()
           for r in c.get("mind_reviews") or [] if r.get("reason") == "broken_logic" and not r.get("undone")]
    return sorted(out, key=lambda r: -(r.get("tick") or 0))


def owner_of(world, review_id):
    """The character a verdict is kept with (one on a conversation shows for everyone who was in it)."""
    return next((c for c in (world.get("characters") or {}).values()
                 for r in c.get("mind_reviews") or [] if r["id"] == review_id), None)


def _reviews_shown(c, world):
    mine = [r for r in c.get("mind_reviews") or []]
    mine += [r for o in (world.get("characters") or {}).values() if o is not c for r in o.get("mind_reviews") or []
             if c.get("id") in (r.get("participants") or [])]
    return sorted(mine, key=lambda r: -(r.get("tick") or 0))[:60]


def view(c, world, memories=60, debug=False):
    """Everything the Review tab shows."""
    tick = world.get("tick", 0)
    use_world(world)
    sh = world.get("mind_shared") or {}
    from systems.circumstances import offer, sentence
    ints = []
    for i in c.get("active_intentions") or []:
        score, bd = _scores(c, world, i)
        ints.append({"key": intention_key(i), "label": intention_label(i, world), "score": round(score, 1),
                     "category": i.get("category"), "comes_back": i.get("category") in NOT_BLOCKED, "need": _ways_shown(c, world, i),
                     "why": why_intention(c, world, i, bd)})
    ints.sort(key=lambda r: -r["score"])
    tops = [{"key": topic_key(i), "label": topic_label(i, world), "score": round((i.get("strength") or 0) * 100),
             "why": why_topic(c, world, i), "options": options_for(c, world, "topic", topic_key(i))}
            for i in sorted(c.get("social_intentions") or [], key=lambda i: -(i.get("strength") or 0))]
    mems = [m for m in c.get("memories") or [] if isinstance(m, dict) and m.get("id") and (debug or m.get("kind") != "debug_event")]
    mems = sorted(mems, key=lambda m: -(m.get("tick") or 0))[:memories]
    return {
        "id": c.get("id"), "name": c.get("name"), "tick": tick, "reasons": REASONS,
        "intentions": ints, "topics": tops,
        "memories": [{"key": m["id"], "label": str(m.get("text") or ""), "tick": m.get("tick"), "kind": m.get("kind"),
                      "tags": list(m.get("tags") or [])[:8], "why": why_memory(c, world, m),
                      "alike": len(memories_like(c, m))} for m in mems],
        "reviews": [{k: v for k, v in r.items() if k not in ("snapshot", "options")}
                    for r in _reviews_shown(c, world)],
        "circumstances": offer(c, world),
        "blocks": [dict(b, not_when=sentence(b.get("circumstances"), world, "they"), all=b in (sh.get("mind_blocks") or [])) for b in (c.get("mind_blocks") or []) + (sh.get("mind_blocks") or [])],
        "lessons": [dict(x, all=True) for x in reversed(sh.get("lessons") or [])] + list(reversed(c.get("mind_lessons") or [])),
        "bias": c.get("mind_bias") or {},
    }
