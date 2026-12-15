"""
systems/intel.py -- what a character has found out about others (the user, 2026-12-15: "make a new tab in inspector called
"Intel" and under secrets log all identified secrets and to whom it belongs, for example a sims phone code ... make a new
data object type that makes for a protocol of what the target did").

c["intel"] = {
    "secrets":   [{"id", "kind": "phone_code" | "secret" | ..., "owner_id", "label", "value", "how", "tick",
                   "secret_id"?, "category"?}],
    "protocols": [PROTOCOL, ...],
}

PROTOCOL -- a record of watching or listening to someone (systems/spying.py) or going through their phone:
    {"id", "kind": "spy" | "eavesdrop" | "snoop", "observer_id", "target_id", "started_tick", "ended_tick",
     "end_reason", "where",
     "entries": [{"tick", "type": "saw" | "heard" | "read" | "found", "text", "speaker_id"?, "with_ids": [...],
                  "where"}]}
A spy protocol holds what was seen and heard, an eavesdrop protocol only what was heard, a snoop protocol what was on
the phone.

Phones carry a passcode (states.passcode, four digits), made the first time anything asks for it.
"""

import random
import uuid

SECRETS_KEPT = 120
PROTOCOLS_KEPT = 40
ENTRIES_KEPT = 300


def _book(c):
    book = c.setdefault("intel", {})
    book.setdefault("secrets", [])
    book.setdefault("protocols", [])
    return book


# ── phone passcodes ──────────────────────────────────────────────────────────────────────────────────────────────────

def phone_code(phone, rng=random):
    """The phone's four-digit passcode, made on first ask."""
    if not phone:
        return None
    st = phone.setdefault("states", {})
    if not st.get("passcode"):
        st["passcode"] = f"{rng.randint(0, 9999):04d}"
    return st["passcode"]


def phone_of(world, owner_id):
    """(phone, where) -- the owner's phone, on them ("carried") or lying somewhere ("placed")."""
    chars = world.get("characters") or {}
    owner = chars.get(owner_id) or {}
    for it in owner.get("inventory") or []:
        if it.get("object_type") == "phone":
            return it, "carried"
    for it in (world.get("placed_items") or {}).values():
        if isinstance(it, dict) and it.get("object_type") == "phone" and it.get("owner_id") == owner_id:
            return it, "placed"
    for c in chars.values():                              # taken by someone else
        for it in c.get("inventory") or []:
            if it.get("object_type") == "phone" and it.get("owner_id") == owner_id:
                return it, f"held by {c.get('id')}"
    return None, None


# ── secrets learned ──────────────────────────────────────────────────────────────────────────────────────────────────

def knows(c, kind, owner_id):
    return next((s for s in (c.get("intel") or {}).get("secrets") or []
                 if s.get("kind") == kind and s.get("owner_id") == owner_id), None)


def knows_code(c, owner_id, phone=None):
    s = knows(c, "phone_code", owner_id)
    if not s:
        return False
    return phone is None or s.get("value") == (phone.get("states") or {}).get("passcode")


def learn(world, c, kind, owner_id, value, how, label=None, **extra):
    """Something found out about owner_id. Returns the entry (an existing one is brought up to date). Remembered too."""
    book = _book(c)
    tick = world.get("tick", 0)
    key = extra.get("secret_id")
    have = next((s for s in book["secrets"] if s.get("kind") == kind and s.get("owner_id") == owner_id
                 and (key is None or s.get("secret_id") == key)), None)
    owner = (world.get("characters") or {}).get(owner_id) or {}
    oname = owner.get("name") or "someone"
    label = label or kind.replace("_", " ")
    if have:
        if have.get("value") == value:
            return have
        have.update({"value": value, "how": how, "tick": tick, "label": label, **extra})
        entry = have
    else:
        entry = {"id": f"intel_{uuid.uuid4().hex[:8]}", "kind": kind, "owner_id": owner_id, "owner_name": oname,
                 "label": label, "value": value, "how": how, "tick": tick, **extra}
        book["secrets"].append(entry)
        del book["secrets"][:-SECRETS_KEPT]
    try:
        from brain.memory import store_memory
        what = f"{oname}'s phone code is {value}" if kind == "phone_code" else f"about {oname}: {value}"
        store_memory(c, f"I found out {what} ({how}).", importance=0.6, tags=["intel", kind], people=[owner_id],
                     tick=tick, source="internal")
    except Exception:                                     # noqa: BLE001
        pass
    return entry


# ── protocols ────────────────────────────────────────────────────────────────────────────────────────────────────────

def start_protocol(world, c, target, kind, where=None):
    book = _book(c)
    p = {"id": f"proto_{uuid.uuid4().hex[:8]}", "kind": kind, "observer_id": c["id"], "target_id": target["id"],
         "target_name": target.get("name"), "started_tick": world.get("tick", 0), "ended_tick": None,
         "end_reason": None, "where": where or target.get("room_id") or target.get("building_id"), "entries": []}
    book["protocols"].append(p)
    del book["protocols"][:-PROTOCOLS_KEPT]
    return p


def protocol(c, pid):
    return next((p for p in (c.get("intel") or {}).get("protocols") or [] if p.get("id") == pid), None)


def log(world, p, typ, text, speaker_id=None, with_ids=None, where=None):
    if not p:
        return None
    e = {"tick": world.get("tick", 0), "type": typ, "text": text}
    if speaker_id:
        e["speaker_id"] = speaker_id
    if with_ids:
        e["with_ids"] = list(with_ids)
    if where:
        e["where"] = where
    p["entries"].append(e)
    del p["entries"][:-ENTRIES_KEPT]
    return e


def end_protocol(world, c, p, reason):
    if not p or p.get("ended_tick") is not None:
        return
    p["ended_tick"] = world.get("tick", 0)
    p["end_reason"] = reason
    try:
        from brain.memory import store_memory
        verb = {"spy": "watched", "eavesdrop": "listened in on", "snoop": "went through the phone of"}.get(p["kind"], "watched")
        n = len(p["entries"])
        store_memory(c, f"I {verb} {p.get('target_name') or 'them'} -- {n} thing{'s' if n != 1 else ''} noted; "
                        f"it ended: {reason}.", importance=0.45, tags=["intel", p["kind"]], people=[p["target_id"]],
                     tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass


# ── the inspector's Intel tab (api/conversation_trace.py) ────────────────────────────────────────────────────────────

def view(c, world):
    chars = world.get("characters") or {}
    name = lambda i: (chars.get(i) or {}).get("name") or i                                    # noqa: E731
    book = c.get("intel") or {}
    secrets = [dict(s, owner_name=name(s.get("owner_id"))) for s in reversed(book.get("secrets") or [])]
    protos = []
    for p in reversed(book.get("protocols") or []):
        q = dict(p, target_name=name(p.get("target_id")))
        q["entries"] = [dict(e, speaker_name=name(e["speaker_id"]) if e.get("speaker_id") else None,
                             with_names=[name(i) for i in e.get("with_ids") or []]) for e in p.get("entries") or []]
        protos.append(q)
    return {"tick": world.get("tick", 0), "secrets": secrets, "protocols": protos}
