"""
systems/conversation_review.py -- the director's verdicts on conversations: a single line taken out or put another way,
or the whole conversation gone. Kept with the other verdicts (systems/mind_review.py: c["mind_reviews"], undo, the bug
list); the inspector's Review tab, Conversations (frontend/src/reviewTab.js) through api/mind_review.py.

A line (change_line)
  goes, or is replaced, wherever it's kept: the talk itself, the archive, each one's log, what its speaker "said lately",
  and what those who were there remember of it. It teaches only the one who SAID it: kind "line" in their mind_reviews,
  with the old words, the new ones and why (if given). The latest are shown to the model as examples of how they talk --
  in their own prompt and in the brief for whoever writes their conversations -- and they count as notes for their
  personal rules (systems/personal_rules.py).

A conversation (invalidate)
  never happened: out of the archive, the logs and everyone's memories (one still going on is ended first). Mostly it's
  the reason for starting it that was wrong, so: why must be said; that becomes a guideline -- for every sim, or (teach_all off) only for the one who started it. With never=True what they were after isn't brought up again, until undone.
  What it did to feelings, and agreements made in it, stay.
"""

import copy
import uuid

from systems import mind_review as MR

EXAMPLES = 6
QUOTE = 160


# ── finding it ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _chars(world):
    return world.get("characters") or {}


def _is(entry, conv_id):
    return entry.get("id", entry.get("conv_id")) == conv_id


def _entry(world, conv_id):
    """The archived conversation, or the copy in someone's log."""
    e = (world.get("conversation_archive") or {}).get(conv_id)
    if e:
        return e
    for c in _chars(world).values():
        for x in c.get("conversation_log") or []:
            if _is(x, conv_id):
                return x
    return None


def _live(world, conv_id):
    conv = (world.get("conversations") or {}).get(conv_id)
    return conv if conv and conv.get("active") else None


def _line_lists(world, conv_id):
    """Every list its lines are in (each once: the archive and a log can share one)."""
    out = []
    conv = (world.get("conversations") or {}).get(conv_id)
    if conv and conv.get("history"):
        out.append(conv["history"])
    e = (world.get("conversation_archive") or {}).get(conv_id)
    if e and e.get("lines"):
        out.append(e["lines"])
    for c in _chars(world).values():
        out.extend(x["lines"] for x in c.get("conversation_log") or [] if _is(x, conv_id) and x.get("lines"))
    return [l for i, l in enumerate(out) if not any(l is m for m in out[:i])]


def _participants(world, conv_id):
    got = (world.get("conversations") or {}).get(conv_id) or _entry(world, conv_id) or {}
    return [p for p in got.get("participants") or [] if p in _chars(world)]


# ── one line ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _same(line, tick, speaker, text):
    return line.get("speaker") == speaker and line.get("tick") == tick and (line.get("utterance") or "") == text


def _swap(lines, tick, speaker, old, new):
    """old -> new (None: out of it) in one list. How many changed."""
    n = 0
    for i in range(len(lines) - 1, -1, -1):
        if _same(lines[i], tick, speaker, old):
            n += 1
            if new is None:
                lines.pop(i)
            else:
                lines[i] = dict(lines[i], utterance=new)
    return n


def _said_lately(c, tick, old, new):
    log = c.get("speech_log")
    if not isinstance(log, list):
        return
    for i in range(len(log) - 1, -1, -1):
        if (log[i].get("utterance") or "") == old and abs((log[i].get("tick") or tick or 0) - (tick or 0)) <= 5:
            if new is None:
                log.pop(i)
            else:
                log[i] = dict(log[i], utterance=new)


def _in_memories(world, conv_id, old, new):
    """What was remembered word for word: the new words, or no longer quoted. Returns copies of what changed."""
    was = []
    for pid in _participants(world, conv_id):
        for m in _chars(world)[pid].get("memories") or []:
            if m.get("conv_id") != conv_id or not any(old in str(x) for x in [m.get("text"), m.get("base_text"), *(m.get("quotes") or [])]):
                continue
            was.append({"owner": pid, "item": copy.deepcopy(m)})
            if m.get("quotes"):
                m["quotes"] = [q.replace(old, new) if new else q for q in m["quotes"] if new or old not in q]
            for k in ("base_text", "text"):
                if m.get(k):
                    m[k] = m[k].replace(old, new or "...")
            if m.get("base_text"):
                from systems.dialogue_memory import render
                render(m)
    return was


def change_line(world, conv_id, tick, speaker, utterance, better="", comment=""):
    """better: what they said instead; "" takes the line out. Returns the review, kept with the speaker."""
    c = _chars(world).get(speaker)
    if not c:
        raise LookupError("whoever said that is no longer here")
    new = MR._clean(better) or None
    if new == utterance:
        raise ValueError("that's what they said already")
    lists = _line_lists(world, conv_id)
    found = next((dict(x) for l in lists for x in l if _same(x, tick, speaker, utterance)), None)
    if found is None:
        raise LookupError("that line is no longer in the conversation")
    who = _participants(world, conv_id)
    remembered = _in_memories(world, conv_id, utterance, new)
    for l in lists:
        _swap(l, tick, speaker, utterance, new)
    _said_lately(c, tick, utterance, new)
    r = {"id": f"mr_{uuid.uuid4().hex[:8]}", "kind": "line", "key": conv_id, "label": utterance[:300], "verdict": "disapprove",
         "reason": None, "comment": MR._clean(comment), "better": new or "", "ranking": [], "options": [],
         "why": why(world, conv_id), "raised_from": None, "tick": world.get("tick", 0), "used": False, "undone": False,
         "bias": {}, "added": [], "all": False, "participants": who, "speaker_name": c.get("name"),
         "snapshot": [{"list": "line", "conv_id": conv_id, "line": found, "new": new, "remembered": remembered}]}
    log = c.setdefault("mind_reviews", [])
    log.append(r)
    del log[:-MR.KEPT]
    from systems.personal_rules import note_given
    note_given(c, world)
    return r


# ── the whole conversation ────────────────────────────────────────────────────────────────────────────────────────────

def _end_it(world, conv):
    """One still going on stops here."""
    entry = (world.get("talk_scripts") or {}).get(conv["id"])
    try:
        if entry:
            from systems.talk_scripts import _finish
            _finish(world, entry, "invalidated")
        else:
            from systems.conversation_outcome import end
            end(world, conv, "invalidated")
    except Exception as exc:                              # noqa: BLE001
        print(f"[conversation_review] ending {conv.get('id')}: {exc!r}")
    if conv.get("active"):
        conv.update(active=False, status="completed", end_reason="invalidated")
    for pid in conv.get("participants") or []:
        if pid in _chars(world):
            _chars(world)[pid]["current_speech"] = None


def _subject(e):
    tags = e.get("tags") if isinstance(e.get("tags"), dict) else {}
    s = e.get("subject") or tags.get("subject") or e.get("topic")
    return s if s and s != "general" else None


def _title(world, e, starter):
    others = " and ".join(MR._name(world, p) for p in e.get("participants") or [] if p != starter)
    s = _subject(e)
    return f"{MR._name(world, starter)} talking to {others or 'someone'}" + (f" about {s}" if s else "")


def invalidate(world, conv_id, comment, reason=None, teach_all=True, never=False):
    """The conversation never happened. comment: why, required. Returns the review, kept with the one who started it."""
    comment = MR._clean(comment)
    if not comment:
        raise ValueError("say why: that's what they learn from")
    if reason and reason not in MR.REASONS:
        raise ValueError(f"unknown reason {reason!r}")
    from systems.conversation_archive import unarchive
    conv = _live(world, conv_id)
    if not conv and not _entry(world, conv_id):
        raise LookupError("that conversation is no longer kept")
    trace = why(world, conv_id)
    if conv:
        _end_it(world, conv)
    e = _entry(world, conv_id)
    if e is None:                                         # nobody had answered yet: it isn't archived
        e = {"id": conv_id, "participants": list(conv["participants"]), "lines": copy.deepcopy(conv.get("history") or []),
             "initiator": ((conv.get("history") or [{}])[0]).get("speaker"), "medium": conv.get("medium", "in_person"),
             "plan": conv.get("plan"), "subject": conv.get("subject"), "topic": conv.get("topic"),
             "names": {p: MR._name(world, p) for p in conv["participants"]}, "ended_tick": world.get("tick", 0)}
    e = copy.deepcopy(e)
    who = [p for p in e.get("participants") or [] if p in _chars(world)]
    starter = e.get("initiator") if e.get("initiator") in who else (who or [None])[0]
    c = _chars(world).get(starter)
    if not c:
        raise LookupError("nobody who was in it is here any more")
    teach_all = bool(teach_all) and reason != "broken_logic"
    r = {"id": f"mr_{uuid.uuid4().hex[:8]}", "kind": "conversation", "key": conv_id, "label": _title(world, e, starter),
         "verdict": "disapprove", "reason": reason, "comment": comment, "better": "", "ranking": [], "options": [],
         "why": trace, "raised_from": None, "tick": world.get("tick", 0), "used": False, "undone": False, "bias": {},
         "added": [], "all": teach_all, "participants": who, "snapshot": [{"list": "conversation", "item": e}]}
    unarchive(world, conv_id)
    for pid, p in _chars(world).items():                  # the log can hold it without the archive; and what they remember
        if any(_is(x, conv_id) for x in p.get("conversation_log") or []):
            p["conversation_log"] = [x for x in p["conversation_log"] if not _is(x, conv_id)]
        ids = {m["id"] for m in p.get("memories") or [] if m.get("conv_id") == conv_id and m.get("id")}
        if ids:
            r["snapshot"] += [dict(g, owner=pid) for g in MR._remove_memories(p, ids)]
    MR.use_world(world)
    if never:
        r["when"] = "never"
        _keep_away(world, c, e, r, teach_all)
    if reason != "broken_logic":
        s = _subject(e)
        MR.add_lesson(MR.shared(world) if teach_all else c, world, r["id"],
                      f"About starting a conversation{f' like the one on {s[:80]}' if s else ''}: {comment}", c.get("name"))
    MR.use_world(world)
    log = c.setdefault("mind_reviews", [])
    log.append(r)
    del log[:-MR.KEPT]
    return r


def _keep_away(world, c, e, r, teach_all):
    """What the one who started it was after doesn't come back: with that person, or -- everyone's -- that
    subject with anyone. A light "just catching up" isn't a want of theirs: only the guideline is for that."""
    plan = ((e.get("plan") or {}).get("speaker") or {}) if isinstance(e.get("plan"), dict) else {}
    name, subject = plan.get("intention"), str(plan.get("subject") or "").strip()
    if not name or plan.get("default"):
        return
    other = next((p for p in e.get("participants") or [] if p != c["id"]), None)
    tick = world.get("tick", 0)
    base = {"kind": "topic", "key": f"{name}|{other or ''}", "subject": subject.lower(),
            "id": f"mb_{uuid.uuid4().hex[:8]}", "review_id": r["id"], "hits": 0, "since": tick,
            "label": f"{MR._words(name)}" + (f" about {subject}" if subject else f" with {MR._name(world, other)}")}
    if teach_all and subject:
        MR.shared(world).setdefault("mind_blocks", []).append(dict(base, any_target=True))
    elif not teach_all or not subject:                    # without a subject it can only be kept from the one it was
        c.setdefault("mind_blocks", []).append(base)
        r["own_block"] = True


def put_back(world, r):
    """mind_review.undo(): the line as it was, or the conversation back."""
    for p in _chars(world).values():
        if p.get("mind_blocks"):
            p["mind_blocks"] = [b for b in p["mind_blocks"] if b.get("review_id") != r["id"]]
    for s in r.get("snapshot") or []:
        if s["list"] == "line":
            line, new = s["line"], s["new"]
            for l in _line_lists(world, s["conv_id"]):
                if new is None:
                    if not any(_same(x, line.get("tick"), line.get("speaker"), line.get("utterance")) for x in l):
                        at = next((i for i, x in enumerate(l) if (x.get("tick") or 0) > (line.get("tick") or 0)), len(l))
                        l.insert(at, dict(line))
                else:
                    _swap(l, line.get("tick"), line.get("speaker"), new, line.get("utterance"))
            if new is not None and line.get("speaker") in _chars(world):
                _said_lately(_chars(world)[line["speaker"]], line.get("tick"), new, line.get("utterance"))
            for m in s.get("remembered") or []:
                for i, x in enumerate((_chars(world).get(m["owner"]) or {}).get("memories") or []):
                    if x.get("id") == m["item"].get("id"):
                        _chars(world)[m["owner"]]["memories"][i] = copy.deepcopy(m["item"])
        elif s["list"] == "conversation":
            from systems.conversation_archive import _to_log
            e = copy.deepcopy(s["item"])
            if len({x.get("speaker") for x in e.get("lines") or []}) < 2:
                continue                                  # nobody had answered: it wasn't kept before either
            e.pop("with", None)
            world.setdefault("conversation_archive", {})[e["id"]] = e
            for pid in e.get("participants") or []:
                if pid in _chars(world):
                    _to_log(_chars(world)[pid], e)
        elif s.get("owner") in _chars(world):
            lst = _chars(world)[s["owner"]].setdefault(s["list"], [])
            if not any(x.get("id") == s["item"].get("id") for x in lst):
                lst.append(copy.deepcopy(s["item"]))
                if s["list"] == "memories":
                    lst.sort(key=lambda m: m.get("tick") or 0)


# ── what is learned from them ─────────────────────────────────────────────────────────────────────────────────────────

def corrections(c, n=EXAMPLES):
    """The latest lines the director changed: ['not "..." but "..." (why)']."""
    q = lambda s: '"' + (s if len(s) <= QUOTE else s[:QUOTE - 3] + "...") + '"'  # noqa: E731
    out = [f"not {q(r['label'])}" + (f" but {q(r['better'])}" if r.get("better") else "")
           + (f" ({r['comment'][:QUOTE]})" if r.get("comment") else "")
           for r in c.get("mind_reviews") or [] if r["kind"] == "line" and not r.get("undone")]
    return out[-n:]


def correction_lines(c):
    """In their own prompt (brain/context_builder.py)."""
    got = corrections(c)
    return ["Lines of yours that were put right. Take on the tone, wording and length of the better ones -- don't repeat "
            "them word for word:\n" + "\n".join(f"- {x}" for x in got)] if got else []


def for_the_writer(c):
    """For whoever writes their conversations (llm/talk_script.py), in the third person: who they are, the rules they
    keep and how they should sound."""
    out = []
    text = (c.get("character_summary") or {}).get("text")
    if text:
        out.append("Who they are: " + " ".join(text.split())[:900])
    from systems.personal_rules import rules
    kept = [r["text"] for r in rules(c, "approved")]
    if kept:
        out.append("Rules they keep, in their own words: " + " ".join(t if t.endswith((".", "!", "?")) else t + "." for t in kept))
    got = corrections(c)
    if got:
        out.append("How they should sound -- lines put right before (take on the tone, wording and length of the better "
                   "ones, never the words themselves): " + "; ".join(got))
    return out


# ── for the Review tab ────────────────────────────────────────────────────────────────────────────────────────────────

def why(world, conv_id):
    e = (world.get("conversations") or {}).get(conv_id) or {}
    a = _entry(world, conv_id) or {}
    plan = e.get("plan") if isinstance(e.get("plan"), dict) else a.get("plan") if isinstance(a.get("plan"), dict) else {}
    lines = a.get("lines") or e.get("history") or []
    out = []
    starter = a.get("initiator") or (lines[0].get("speaker") if lines else None)
    if starter:
        out.append({"k": "Started by", "v": MR._name(world, starter), "tick": a.get("started_tick") or e.get("started_at")})
    for side, k in (("speaker", "They wanted to"), ("listener", "The other wanted to")):
        p = plan.get(side) or {}
        if p.get("intention"):
            out.append({"k": k, "v": MR._words(p["intention"]) + (f" about {p['subject']}" if p.get("subject") else "")
                        + (f" -- {p['reason']}" if p.get("reason") else "")})
    t = plan.get("topic") or {}
    if t.get("subject") or t.get("label"):
        out.append({"k": "Topic", "v": str(t.get("subject") or t.get("label"))})
    if a.get("end_reason"):
        out.append({"k": "Ended", "v": MR._words(a["end_reason"])})
    for x in (a.get("consequences") or [])[:3]:
        if isinstance(x, dict) and x.get("what"):
            out.append({"k": "It changed", "v": str(x["what"])})
    return out


def view(c, world, limit=20):
    """c's conversations, going on or kept, the latest first."""
    rows, seen = [], set()

    def add(e, lines, active):
        cid = e.get("id") or e.get("conv_id")
        lines = [x for x in lines or [] if x.get("utterance")]
        if cid in seen or not lines:
            return
        seen.add(cid)
        ps = [p for p in e.get("participants") or []]
        starter = e.get("initiator") or lines[0].get("speaker")
        rows.append({"key": cid, "active": active, "medium": e.get("medium") or "in_person", "subject": _subject(e),
                     "with": [MR._name(world, p) for p in ps if p != c["id"]], "started_by": MR._name(world, starter),
                     "tick": lines[-1].get("tick"), "why": why(world, cid),
                     "lines": [{"tick": x.get("tick"), "speaker": x.get("speaker"), "name": MR._name(world, x.get("speaker")),
                                "utterance": x["utterance"]} for x in lines]})
    for conv in (world.get("conversations") or {}).values():
        if conv.get("active") and c["id"] in (conv.get("participants") or []):
            add(conv, conv.get("history"), True)
    for e in reversed(c.get("conversation_log") or []):
        add(e, e.get("lines"), False)
    rows.sort(key=lambda r: (not r["active"], -(r["tick"] or 0)))
    return rows[:limit]
