# =========================================================
# SHARED INBOX
# One inbox shape for every message kind (call/text/email/voicemail),
# used by both characters (c["inbox"]) and businesses
# (world["businesses"][key]["inbox"]) -- see systems/business_support.py
# for the business-side background processing that drains these.
# =========================================================

# A character's inbox is their ONE message store (the user, 2026-12-15: "all forms of messages whether e-mail, sms or
# voicemail, messaging apps are all supposed to go to the same message store for each character, and tagged somewhere
# with what kind"): every call, text, email and voicemail, in AND out -- "kind" says what it was, "dir" which way
# (outgoing ones are read already). The inspector's Phone Log is this list, newest first (entries() below).
MAX_INBOX_ENTRIES = 300
KINDS = ("call", "text", "email", "voicemail", "app")     # text = SMS; app = a messaging app


def get_character_inbox(c):
    return c.setdefault("inbox", [])


def get_business_state(world, company_key):
    return world.setdefault("businesses", {}).setdefault(company_key, {"inbox": []})


def get_business_inbox(world, company_key):
    return get_business_state(world, company_key).setdefault("inbox", [])


def add_message(inbox, kind, frm, to, body, tick, metadata=None, direction="in"):
    """Append a message and cap the inbox length. `kind` is what actually
    happened (call/text/email/voicemail), not the medium requested --
    e.g. a failed call attempt lands as kind="voicemail", not "call"."""
    entry = {
        "id":       f"msg_{tick}_{len(inbox)}",
        "kind":     kind,
        "from":     frm,
        "to":       to,
        "body":     body,
        "tick":     tick,
        "dir":      direction,
        "read":     direction == "out",
        "metadata": metadata or {},
    }
    inbox.append(entry)
    del inbox[:-MAX_INBOX_ENTRIES]
    return entry


def unread_count(inbox, kind=None):
    return sum(
        1 for m in inbox
        if not m.get("read") and m.get("dir", "in") == "in" and (kind is None or m.get("kind") == kind)
    )


# =========================================================
# EVERY CALL / TEXT / EMAIL / VOICEMAIL, IN AND OUT
# =========================================================

def _name(world, cid):
    c = (world.get("characters") or {}).get(cid) or {}
    return c.get("name") or str(cid or "someone").replace("_", " ")


def record(world, c, kind, direction, other_id, body=None, tick=None, conv_id=None, note=None, other_name=None):
    """One call / text / email / voicemail on c's message store, either way."""
    if not c:
        return None
    tick = world.get("tick", 0) if tick is None else tick
    md = {"with_name": other_name or _name(world, other_id)}
    if conv_id:
        md["conv_id"] = conv_id
    if note:
        md["note"] = note
    frm, to = (other_id, c.get("id")) if direction == "in" else (c.get("id"), other_id)
    try:                                                  # caller ID: now they have each other's number
        from systems.phone_numbers import on_message
        on_message(world, c, kind, direction, other_id)
    except Exception:                                     # noqa: BLE001
        pass
    return add_message(get_character_inbox(c), kind, frm, to, body, tick, metadata=md, direction=direction)


def on_line(world, conv, speaker_id, tick, utterance=None):
    """brain/conversations.py::add_message: a line of a remote conversation onto the message stores -- a call once (out
    for whoever placed it, participants[0]; in for the other), every text / email for the sender and each recipient."""
    medium = conv.get("medium") or "in_person"
    if medium not in ("call", "text", "email"):
        return
    chars = world.get("characters") or {}
    parts = [p for p in conv.get("participants") or [] if p]
    try:                                                  # a line from them: anyone trying to reach them has an answer
        from systems.contact_attempts import got_reply
        for p in parts:
            if p != speaker_id:
                got_reply(world, speaker_id, p)
    except Exception:                                     # noqa: BLE001
        pass
    if medium == "call":
        if conv.get("_store_logged"):
            return
        conv["_store_logged"] = True
        caller = parts[0] if parts else speaker_id
        callee = next((p for p in parts if p != caller), None)
        record(world, chars.get(caller), "call", "out", callee, None, tick, conv.get("id"))
        record(world, chars.get(callee), "call", "in", caller, None, tick, conv.get("id"))
        return
    for p in parts:
        if p == speaker_id:
            others = [q for q in parts if q != p]
            record(world, chars.get(p), medium, "out", others[0] if others else None, utterance, tick, conv.get("id"))
        else:
            record(world, chars.get(p), medium, "in", speaker_id, utterance, tick, conv.get("id"))


def entries(c, world, limit=200):
    """The Phone Log: every call / text / email / voicemail on c's store, newest first -- plus, de-duplicated, what was
    sent before the store held outgoing ones (texts in the device log, remote conversations still on record)."""
    out = []
    have = set()
    for m in c.get("inbox") or []:
        if m.get("kind") not in KINDS:
            continue
        d = m.get("dir", "in")
        other = m.get("from") if d == "in" else m.get("to")
        md = m.get("metadata") or {}
        out.append({"tick": m.get("tick"), "kind": m.get("kind"), "dir": d, "with": other,
                    "with_name": md.get("with_name") or md.get("from_name") or _name(world, other),
                    "note": md.get("note") or ("missed call" if m.get("kind") == "voicemail" and d == "in" else None),
                    "conv_id": md.get("conv_id"), "id": m.get("id"), "read": m.get("read")})
        have.add((m.get("kind"), d, other, m.get("tick")))
    convs = {e.get("conv_id") for e in out if e.get("conv_id")}

    def put(kind, d, other, tick, name=None, note=None, connected=False):
        if tick is None or (kind, d, other, tick) in have:
            return
        have.add((kind, d, other, tick))
        out.append({"tick": tick, "kind": kind, "dir": d, "with": other, "with_name": name or _name(world, other),
                    "note": note, "connected": connected})

    for v in c.get("sent_voicemails") or []:            # left before outgoing ones went on the store
        put("voicemail", "out", v.get("to"), v.get("tick"), v.get("to_name"), "no answer")
    for s in c.get("screen_log") or []:                  # sent from the device (systems/screen_activity.py)
        who = s.get("with") or ((s.get("results") or {}).get("sent") or {}).get("to")
        if s.get("action") in ("phone_send_text", "text") and who:
            put("text", "out", who, s.get("since_tick"))
        elif s.get("action") in ("phone_call", "call") and who:
            put("call", "out", who, s.get("since_tick"))
    for e in c.get("conversation_log") or []:            # remote conversations still on record
        medium = e.get("medium") or "in_person"
        cid = e.get("id") or e.get("conv_id")
        if medium not in ("call", "text", "email") or cid in convs:
            continue
        others = [p for p in e.get("participants") or [] if p != c.get("id")]
        lines = e.get("lines") or []
        if medium == "call":
            first = (e.get("participants") or [None])[0]
            put("call", "out" if first == c.get("id") else "in", others[0] if others else None,
                e.get("started_tick") or (lines[0].get("tick") if lines else None), connected=bool(lines))
        else:
            for ln in lines:
                sp = ln.get("speaker")
                put(medium, "out" if sp == c.get("id") else "in",
                    (others[0] if others else None) if sp == c.get("id") else sp, ln.get("tick"))
    out.sort(key=lambda e: e.get("tick") or 0, reverse=True)
    return out[:limit]
