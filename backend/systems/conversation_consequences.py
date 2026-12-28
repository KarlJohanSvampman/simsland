"""
systems/conversation_consequences.py -- what a conversation changes (design doc, "Consequences").

Much of it already exists and stays where it is: the AI that reads a finished conversation decides issues, standing,
agreements and rumours (social/discourse.py). This adds the part that runs through the moves, the depth reached and
the threads:

  from_moves(world, conv, a, b, said)     right when it ends, from the lines actually said (their act and move):
      someone opened up and was met with empathy   -> they trust the other more, and feel lighter
      someone listened and empathized              -> the other warms to them, their stress eases
      they joked together                          -> a little closer
      a compliment                                 -> a lift in mood
      it escalated, or one kept challenging        -> resentment, a hotter temper
      one pulled back while the other wanted something from it -> a small disappointment
      they flirted with each other                 -> attraction grows (grown-ups, not family)
      what someone wanted from it was refused or brushed off -> the intention isn't spent
  after_reading(world, entry, tags)       once the reader has read it (llm/conversation_tags.py):
      threads opened, followed up, closed           -> systems/conversation_threads.py
      how deep it got                               -> the pair's depth history (conversation_moves.py)
      someone confided something                    -> the listener knows it (a secret is revealed to them), a memory
                                                       of being told, and trust both ways
      they found a shared interest                  -> noted on both sides; something to bond over

Each change is listed on the conversation's plan (conv["plan"]["consequences"]) and the archive entry, so the
Inspector can show what a conversation did.
"""

from brain.relationships import modify_relationship

UNMET = {"refuse", "dismissive", "insult", "accuse"}


def _first(c):
    return str(c.get("name") or c.get("id") or "").split(" ")[0]


def _stress(c, delta):
    c["stress"] = max(0.0, min(100.0, float(c.get("stress") or 0) + delta))


def _note(out, who, what):
    out.append({"who": who, "what": what})


def from_moves(world, conv, a, b, said):
    """said: [{"speaker": id, "move": str|None, "act": str|None}] -- the lines that were actually said, in order."""
    out = []
    if not said or not a or not b:
        return out
    ppl = {a["id"]: a, b["id"]: b}
    by = {pid: [x for x in said if x.get("speaker") == pid] for pid in ppl}
    moves = {pid: [x.get("move") for x in by[pid]] for pid in ppl}
    acts = {pid: [x.get("act") for x in by[pid]] for pid in ppl}
    for me_id, me in ppl.items():
        other = b if me is a else a
        oid = other["id"]
        # opened up -- and how it was met: the line after a disclose
        for i, x in enumerate(said):
            if x.get("speaker") != me_id or x.get("move") != "disclose":
                continue
            reply = next((y for y in said[i + 1:] if y.get("speaker") == oid), None)
            if reply and (reply.get("move") in ("empathize", "acknowledge", "relate") or reply.get("act") in
                          ("comfort", "supportive")):
                modify_relationship(me, oid, "trust", 2.0)
                modify_relationship(me, oid, "comfort", 1.5)
                _stress(me, -4)
                _note(out, me_id, f"opened up to {_first(other)} and was met kindly")
            elif reply and (reply.get("move") in ("challenge", "withdraw", "escalate") or reply.get("act") in UNMET):
                modify_relationship(me, oid, "trust", -2.0)
                _note(out, me_id, f"opened up to {_first(other)} and regretted it")
            modify_relationship(other, me_id, "familiarity", 1.0)
            break
        n_emp = moves[me_id].count("empathize") + acts[me_id].count("comfort") + acts[me_id].count("supportive")
        if n_emp:
            modify_relationship(other, me_id, "friendship", min(2.0, 0.75 * n_emp))
            _stress(other, -min(6, 2 * n_emp))
            _note(out, oid, f"felt listened to by {_first(me)}")
        if acts[me_id].count("compliment"):
            _stress(other, -1.5)
            modify_relationship(other, me_id, "friendship", 0.5)
            _note(out, oid, f"was lifted by {_first(me)}'s compliment")
        hard = moves[me_id].count("escalate") * 2 + moves[me_id].count("challenge") + \
            sum(1 for x in acts[me_id] if x in ("insult", "accuse", "argue"))
        if hard >= 2:
            modify_relationship(other, me_id, "resentment", min(6.0, 1.5 * hard))
            modify_relationship(other, me_id, "friendship", -min(3.0, 0.75 * hard))
            _stress(other, hard)
            _note(out, oid, f"was left bristling at {_first(me)}")
        if moves[me_id].count("withdraw") and not ((conv.get("plan") or {}).get(_side(conv, oid)) or {}).get("default"):
            modify_relationship(other, me_id, "friendship", -0.5)
            _note(out, oid, f"felt {_first(me)} pull away")
    a_id, b_id = a["id"], b["id"]
    if moves[a_id].count("joke") and moves[b_id].count("joke"):
        modify_relationship(a, b_id, "friendship", 0.5)
        modify_relationship(b, a_id, "friendship", 0.5)
        from systems.meters import tagged
        tagged(a, world, "laughed_together", f"laughed with {_first(b)}")
        tagged(b, world, "laughed_together", f"laughed with {_first(a)}")
        _note(out, None, "they laughed together")
    if acts[a_id].count("flirt") and acts[b_id].count("flirt") and _may_flirt(a, b):
        for x, y in ((a, b), (b, a)):
            rel = x.setdefault("relationships", {}).setdefault(y["id"], {})
            rel["attraction"] = round(min(100.0, float(rel.get("attraction") or 0) + 3.0), 3)
            rel["romantic_interest"] = round(min(100.0, float(rel.get("romantic_interest") or 0) + 2.0), 3)
        _note(out, None, "they flirted with each other")
    return out


def _side(conv, pid):
    plan = conv.get("plan") or {}
    return "speaker" if (plan.get("speaker") or {}).get("id") == pid else "listener"


def _may_flirt(a, b):
    rel = (a.get("relationships") or {}).get(b["id"]) or {}
    return (a.get("age") or 0) >= 16 and (b.get("age") or 0) >= 16 and not rel.get("kinship")


def wanted_met(said, me_id, other_id):
    """Was what me wanted from it met? Not when the other refused it or brushed it off."""
    return not any(x.get("speaker") == other_id and x.get("act") in UNMET for x in said)


# ── after the reader ──────────────────────────────────────────────────────────────────────────────────────────────────

def after_reading(world, entry, tags):
    chars = world.get("characters") or {}
    ps = [p for p in entry.get("participants") or [] if p in chars]
    if len(ps) < 2 or not tags:
        return []
    a, b = chars[ps[0]], chars[ps[1]]
    by_name = {}
    for pid in ps:
        nm = chars[pid].get("name") or ""
        by_name[nm.lower()] = pid
        by_name[nm.split(" ")[0].lower()] = pid
    out = []
    try:
        from systems.conversation_threads import apply_reading
        touched = apply_reading(world, entry, tags)
        if touched:
            entry["thread_ids"] = touched
    except Exception as exc:                              # noqa: BLE001
        print(f"[consequences] threads: {exc!r}")
    disclosures = tags.get("disclosures") or []
    try:
        from systems.conversation_moves import note_depth
        note_depth(a, b, int(tags.get("depth_reached") or 1), disclosed=len(disclosures))
    except Exception as exc:                              # noqa: BLE001
        print(f"[consequences] depth: {exc!r}")
    tick = int(world.get("tick", 0) or 0)
    for d in disclosures:
        teller = chars.get(by_name.get(str(d.get("by") or "").lower()))
        if not teller:
            continue
        listener = b if teller is a else a
        try:
            from systems.conversation_disclosure import reveal
            s = reveal(world, teller, listener, d.get("what"))
        except Exception as exc:                          # noqa: BLE001
            print(f"[consequences] disclosure: {exc!r}")
            s = None
        modify_relationship(teller, listener["id"], "trust", 1.0)
        modify_relationship(listener, teller["id"], "trust", 1.0)
        try:
            from brain.memory import store_memory
            store_memory(listener, f"{teller.get('name', 'Someone')} confided in me: {d['what']}.",
                         importance=0.65 if s else 0.5, tags=["confided", "secret"] if s else ["confided"],
                         tick=tick, people=[teller["id"]], source="conversation", conv_id=entry.get("id"))
        except Exception as exc:                          # noqa: BLE001
            print(f"[consequences] memory: {exc!r}")
        _note(out, listener["id"], f"learned {'a secret' if s else 'something personal'} from {_first(teller)}: "
                                   f"{d['what']}")
    for interest in tags.get("shared_interests") or []:
        for x, y in ((a, b), (b, a)):
            rel = x.setdefault("relationships", {}).setdefault(y["id"], {})
            have = rel.setdefault("shared_interests", [])
            if interest not in have:
                have.append(interest)
                del have[:-8]
        modify_relationship(a, b["id"], "friendship", 1.0)
        modify_relationship(b, a["id"], "friendship", 1.0)
        try:
            from systems.conversation_motivation import raise_intention
            for x, y in ((a, b), (b, a)):
                raise_intention(x, world, "bond", y["id"], 0.3, f"you both like {interest}", subject=interest)
        except Exception:                                 # noqa: BLE001
            pass
        _note(out, None, f"found they both like {interest}")
    if out:
        entry.setdefault("consequences", []).extend(out)
    return out
