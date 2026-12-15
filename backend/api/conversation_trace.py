"""
/admin/convtrace/{id} -- a character's conversations for VR "Conversations" (frontend/src/vrConversations.js), most
recent first: the ones going on now (world["conversations"]) and the finished ones they keep (c["conversation_log"],
systems/conversation_archive.py). Each: who, how (in person / call / text), when it started and ended (None while
it's going on) and why it ended, subject / tone / topic, every line said (tick, who, the words, speech act), and --
for one going on in person, when asked (reach=1) -- whether the others are really within sight and earshot now
(systems/conversation_reach.py).
"""

from fastapi import APIRouter, HTTPException

from db import read_world

router = APIRouter(prefix="/admin/convtrace", tags=["convtrace"])


def _voicemail_rows(c, names):
    """Calls nobody picked up (systems/voicemail.py): voicemails left for them (their inbox) and by them. The user,
    2026-12-15: "calls ... when not answered then it should be a voicemail that should show on the comms tab"."""
    rows = []
    for m in c.get("inbox") or []:
        if m.get("kind") != "voicemail" or m.get("dir", "in") != "in":
            continue
        md = m.get("metadata") or {}
        who = md.get("from_name") or names.get(m.get("from")) or str(m.get("from") or "someone").replace("_", " ")
        why = md.get("decline_reason")
        rows.append({"id": m.get("id"), "active": False, "medium": "voicemail", "with": [who],
                     "started_tick": m.get("tick"), "ended_tick": m.get("tick"),
                     "end_reason": ("missed call -- " + ("they didn't pick up: " + why if why else "no answer")
                                    + (" (heard)" if m.get("read") else " (not listened to yet)")),
                     "subject": md.get("topic"), "topic": md.get("topic"), "tone": None, "direction": "in",
                     "lines": [{"tick": m.get("tick"), "speaker_name": who, "utterance": m.get("body") or ""}]})
    sent = [{"id": m.get("id"), "to": m.get("to"), "to_name": (m.get("metadata") or {}).get("with_name"),
             "body": m.get("body"), "tick": m.get("tick")}
            for m in c.get("inbox") or [] if m.get("kind") == "voicemail" and m.get("dir") == "out"]
    for v in list(c.get("sent_voicemails") or []) + sent:      # (sent_voicemails: before they went on the store)
        who = v.get("to_name") or names.get(v.get("to")) or "someone"
        rows.append({"id": v.get("id"), "active": False, "medium": "voicemail", "with": [who],
                     "started_tick": v.get("tick"), "ended_tick": v.get("tick"),
                     "end_reason": "called, no answer -- left a voicemail"
                                   + (f" ({v['decline_reason']})" if v.get("decline_reason") else ""),
                     "subject": None, "topic": None, "tone": None, "direction": "out",
                     "lines": [{"tick": v.get("tick"), "speaker_name": c.get("name"), "utterance": v.get("body") or ""}]})
    return rows


def _lines(raw, names, chars=None, conv_id=None):
    from systems.dialogue_feedback import find
    out = []
    for h in raw or []:
        if not h.get("utterance"):
            continue
        sp = h.get("speaker")
        row = {"tick": h.get("tick"), "speaker": sp, "speaker_name": names.get(sp, sp), "utterance": h.get("utterance"),
               "speech_act": h.get("speech_act")}
        note = find((chars or {}).get(sp) or {}, conv_id, h.get("tick"), h.get("utterance")) if conv_id else None
        if note:                                  # the director's note on it (systems/dialogue_feedback.py)
            row["feedback"] = {k: note.get(k) for k in ("id", "verdict", "comment", "suggestion")}
        out.append(row)
    return out


def _script_state(world, conv):
    """A conversation being played out from a script (systems/talk_scripts.py): where it's at."""
    e = (world.get("talk_scripts") or {}).get(conv.get("id"))
    if not e:
        return None
    from systems import speech_queue
    t = world.get("tick", 0)
    names = {k: (v.get("name") or k) for k, v in (world.get("characters") or {}).items()}
    upcoming = sorted((i for q in (world.get("speech_queue") or {}).values() for i in q if i.get("conv_id") == conv["id"]),
                      key=lambda i: i.get("seq", 0))
    return {"status": e.get("status"), "medium": e.get("medium"), "queued": speech_queue.count(world, conv["id"]),
            "upcoming": [{"speaker_name": names.get(i["speaker"], i["speaker"]), "utterance": i.get("text"),
                          "speech_act": i.get("act")} for i in upcoming],
            "said": e.get("next_seq", 0), "next_in_s": (e["next_due"] - t) if e.get("next_due") is not None else None,
            "read_in_s": (e["read_due"] - t) if e.get("read_due") is not None else None}


@router.get("/{char_id}/phone_log")
def phone_log_route(char_id: str, sim_id: str = "default", limit: int = 200):
    """The inspector's Phone Log: every call, text, email and voicemail, in and out, newest first, just when and who
    (systems/inbox.py: their one message store)."""
    with read_world(sim_id) as world:
        c = (world.get("characters") or {}).get(char_id)
        if not c:
            raise HTTPException(404, f"no character '{char_id}'")
        from systems.inbox import entries
        return {"tick": world.get("tick", 0), "entries": entries(c, world, max(1, min(500, limit)))}


@router.get("/{char_id}/household_items")
def household_items_route(char_id: str, sim_id: str = "default"):
    """The inspector's Household tab: everything their household has, where it is and whose it is
    (systems/household_roster.py)."""
    with read_world(sim_id) as world:
        c = (world.get("characters") or {}).get(char_id)
        if not c:
            raise HTTPException(404, f"no character '{char_id}'")
        hh = (world.get("households") or {}).get(c.get("household_id"))
        if not hh:
            return {"household": None, "rows": [], "rooms": [], "counts": {"items": 0, "common": 0, "by_owner": {}}}
        from systems.household_roster import roster
        return roster(world, hh)


@router.get("/{char_id}/purchases")
def purchases_route(char_id: str, sim_id: str = "default"):
    """The inspector's Purchases tab (systems/purchases.py)."""
    with read_world(sim_id) as world:
        c = (world.get("characters") or {}).get(char_id)
        if not c:
            raise HTTPException(404, f"no character '{char_id}'")
        from systems.purchases import view
        return view(c, world)


@router.get("/{char_id}/emergencies")
def emergencies_route(char_id: str, sim_id: str = "default", everyone: bool = False):
    """The inspector's Emergencies tab (systems/emergencies_view.py)."""
    with read_world(sim_id) as world:
        c = (world.get("characters") or {}).get(char_id)
        if not c:
            raise HTTPException(404, f"no character '{char_id}'")
        from systems.emergencies_view import view
        return view(c, world, everyone=everyone)


@router.get("/{char_id}/intel")
def intel_route(char_id: str, sim_id: str = "default"):
    """The inspector's Intel tab: secrets they've found out about others (phone codes, ...) and their protocols of
    spying / eavesdropping / going through a phone (systems/intel.py)."""
    with read_world(sim_id) as world:
        c = (world.get("characters") or {}).get(char_id)
        if not c:
            raise HTTPException(404, f"no character '{char_id}'")
        from systems.intel import view
        return view(c, world)


@router.get("/{char_id}")
def convtrace(char_id: str, sim_id: str = "default", limit: int = 40, reach: bool = False, remote: bool = False):
    """remote=1: only calls, texts and emails, picked before the limit (the Comms tab; live 2026-12-10 the last 60
    were all in person, so the tab showed none). reach=1: for a conversation going on in person, whether they can really see and hear each other now (the VR
    view). That needs the map, so it's worked out on a copy of the world, outside the lock -- live 2026-11-28, done on
    the live world under read_world() it hung the gateway. Everything else is read in place: a copy costs seconds."""
    with read_world(sim_id) as world:
        out = _convtrace(world, char_id=char_id, limit=limit, remote=remote)
    if reach and any(r.get("medium") == "in_person" and r.get("active") for r in out["conversations"]):
        from db import load_world
        _add_reach(load_world(sim_id), char_id, out)
    return out


def _add_reach(world, char_id, out):
    from systems.conversation_reach import check_pair
    chars = world.get("characters") or {}
    c = chars.get(char_id)
    if not c:
        return
    for row in out["conversations"]:
        conv = (world.get("conversations") or {}).get(row["id"])
        if not row.get("active") or row.get("medium") != "in_person" or not conv:
            continue
        row["reach_now"] = {}
        for oid in conv.get("participants") or []:
            if oid != char_id and oid in chars and chars[oid].get("x") is not None:
                r = check_pair(world, c, chars[oid])
                row["reach_now"][chars[oid].get("name") or oid] = {"ok": r["ok"], "issues": r["issues"],
                                                                  "distance": r["distance"]}


def _convtrace(world, char_id, limit, remote=False):
    chars = world.get("characters") or {}
    c = chars.get(char_id)
    if not c:
        raise HTTPException(404, f"no character '{char_id}'")
    names = {k: v.get("name") for k, v in chars.items()}
    rows, seen = [], set()
    for conv in (world.get("conversations") or {}).values():
        if not conv.get("active") or char_id not in (conv.get("participants") or []) or conv.get("_archived"):
            continue
        if remote and conv.get("medium", "in_person") == "in_person":
            continue
        lines = _lines(conv.get("history"), names, chars, conv["id"])
        if not lines and not _script_state(world, conv):
            continue
        reach = None                                     # filled in by _add_reach() when asked for
        rows.append({"id": conv["id"], "active": True, "medium": conv.get("medium", "in_person"),
                     "with": [names.get(p, p) for p in conv["participants"] if p != char_id],
                     "started_tick": conv.get("started_at"), "ended_tick": None, "end_reason": None,
                     "subject": conv.get("subject"), "topic": conv.get("topic"), "tone": conv.get("tone"),
                     "type": conv.get("conversation_type"), "lines": lines, "reach_now": reach,
                     "script": _script_state(world, conv)})
        seen.add(conv["id"])
    for e in reversed(c.get("conversation_log") or []):
        cid = e.get("id") or e.get("conv_id")
        if cid in seen or (remote and e.get("medium", "in_person") == "in_person"):
            continue
        seen.add(cid)
        nm = dict(names, **(e.get("names") or {}))
        tags = e.get("tags") or {}
        rows.append({"id": cid, "active": False, "medium": e.get("medium", "in_person"),
                     "with": [w.get("name") or w.get("id") for w in e.get("with") or []] or
                             [nm.get(p, p) for p in e.get("participants") or [] if p != char_id],
                     "started_tick": e.get("started_tick"), "ended_tick": e.get("ended_tick"), "end_reason": e.get("end_reason"),
                     "subject": e.get("subject") or (tags.get("subject") if isinstance(tags, dict) else None),
                     "topic": e.get("topic"), "tone": e.get("tone") or (tags.get("tone") if isinstance(tags, dict) else None),
                     "lines": _lines(e.get("lines"), nm, chars, cid)})
    if remote:
        rows += _voicemail_rows(c, names)
    rows.sort(key=lambda r: (r["ended_tick"] is None, r["ended_tick"] or (r["lines"][-1]["tick"] if r["lines"] else 0)), reverse=True)
    return {"tick": world.get("tick", 0), "name": c.get("name"), "conversations": rows[:max(1, min(60, limit))]}
