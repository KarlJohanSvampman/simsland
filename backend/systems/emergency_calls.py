"""
systems/emergency_calls.py -- a 911 call is a real call: the AI writes it, and it's kept as a conversation.

Every call to emergency services goes through systems/emergency.py::create_911_call (a character's call_911 action,
the automatic reports of fires, fights and medical emergencies, a guest's call). Until now that left one line -- the
event "Called 911: There's a fire!" -- and no call anyone could read.

Now each call is also written out as an official 911 call between the caller and the dispatcher ("911, what is your
emergency?" ... address, what happened, is anyone hurt, are you safe, help is on the way), by the AI on a background
worker (llm/emergency_call.py), from what the caller actually knows: who they are, where they are, what the incident
is and who's involved, and how they're feeling. It's archived like any other conversation (medium "call", subject
"911 call: fire"), so it shows in the caller's Conversations tab and the archive. If the AI can't write it, a plain
call is written from the same facts -- there's always a record.

The dispatcher is one character (world["characters"]["emergency_dispatcher"], a workplace NPC who never thinks or
moves), so the call has someone on the other end.
"""

from systems.states import mind
import uuid

from core import scheduler as _scheduler

OWNER = "emergency_calls"
SWEEP_S = 30
DISPATCHER_ID = "emergency_dispatcher"
SERVICE_NAME = {"police": "the police", "fire": "the fire department", "medical": "an ambulance"}


def dispatcher(world):
    chars = world.setdefault("characters", {})
    d = chars.get(DISPATCHER_ID)
    if not d:
        d = chars[DISPATCHER_ID] = {
            "id": DISPATCHER_ID, "name": "911 Dispatcher", "first_name": "Dispatcher", "family_name": "",
            "sex": "female", "age": 40, "traits": [], "physical_traits": [], "company_id": "emergency_services",
            "role": "emergency_dispatcher", "is_workplace_npc": True, "relationships": {}, "employed": True,
        }                                   # the same shape as a workplace NPC (systems/workplace_npc.py)
    return d


def _where(world, c):
    """Where the caller is, as they'd tell a dispatcher."""
    parts = []
    room = c.get("current_zone") or c.get("zone_key")
    bid = c.get("building_id")
    b = (world.get("buildings") or {}).get(bid) or {}
    h = (world.get("households") or {}).get(c.get("household_id")) or {}
    if b:
        name = b.get("name") or b.get("address")
        if name:
            parts.append(str(name))
        if h and h.get("building_id") == bid:
            parts.append(f"the {h.get('name') or h.get('surname', '')} home".replace("  ", " "))
    if room:
        parts.append(f"in the {str(room).split(':')[-1].replace('_', ' ')}")
    return ", ".join(p for p in parts if p) or f"near ({c.get('x')}, {c.get('y')})"


def request(world, caller, call):
    """What the AI needs to write the call."""
    chars = world.get("characters") or {}
    inc = next((i for i in world.get("incidents") or [] if i.get("id") == call.get("incident_id")), {}) or {}
    involved = []
    for pid in inc.get("participants") or []:
        p = chars.get(pid)
        if p and pid != caller["id"]:
            role = "attacker" if pid == inc.get("offender_id") else ("victim" if pid == inc.get("victim_id") else "")
            involved.append(f"{p.get('name')} ({p.get('age', '?')})" + (f", the {role}" if role else ""))
    if caller["id"] in (inc.get("participants") or []):
        me = "the attacker" if caller["id"] == inc.get("offender_id") else (
            "the victim" if caller["id"] == inc.get("victim_id") else "involved")
    else:
        me = "a witness"
    return {
        "call_id": call["id"], "service": call.get("type"), "report": call.get("report"),
        "incident_type": inc.get("type") or call.get("type"), "incident_detail": inc.get("description") or inc.get("details"),
        "caller": {"id": caller["id"], "name": caller.get("name"), "age": caller.get("age"),
                   "emotion": mind(caller), "stress": round(float(caller.get("stress") or 0)),
                   "traits": list(caller.get("traits") or [])[:5], "role": me},
        "where": _where(world, caller), "involved": involved,
        "injured": bool(inc.get("injured") or inc.get("victim_injured")),
        "responder": SERVICE_NAME.get(call.get("type"), "help"),
    }


def fallback(req):
    """A plain call from the same facts, when the AI can't write one."""
    c = req["caller"]
    lines = [
        ("dispatcher", "911, what is your emergency?"),
        ("caller", req.get("report") or "There's an emergency."),
        ("dispatcher", "What is the address of your emergency?"),
        ("caller", f"I'm at {req['where']}."),
        ("dispatcher", "Is anyone hurt?"),
        ("caller", "Yes -- please hurry." if req.get("injured") else "I don't think so, not yet."),
        ("dispatcher", f"Okay. Can I have your name?"),
        ("caller", f"{c.get('name')}."),
        ("dispatcher", f"Thank you, {str(c.get('name') or '').split(' ')[0]}. I'm sending {req['responder']} now. "
                       f"Stay somewhere safe and stay on the line if you can."),
    ]
    return lines


def start(world, caller, call):
    """systems/emergency.py::create_911_call: queue the AI to write it."""
    try:
        from systems import bg_llm
        from llm.emergency_call import write
        req = request(world, caller, call)
        call["_transcript_req"] = req
        world.setdefault("_pending_911", []).append(call["id"])
        bg_llm.submit(f"911:{call['id']}", write, req)
    except Exception as exc:                             # noqa: BLE001
        print(f"[emergency_calls] start: {exc!r}")


def keep(world, call, lines):
    """Archive the finished call as a conversation."""
    chars = world.get("characters") or {}
    caller = chars.get(call.get("caller"))
    if not caller or not lines:
        return None
    d = dispatcher(world)
    tick = call.get("tick") or world.get("tick", 0)
    history = []
    for n, (who, text) in enumerate(lines):
        history.append({"tick": tick + n * 5, "speaker": d["id"] if who == "dispatcher" else caller["id"],
                        "utterance": str(text).strip(), "speech_act": "inform"})
    conv = {"id": f"conv_911_{call['id']}", "participants": [caller["id"], d["id"]], "medium": "call",
            "started_at": tick, "last_update": history[-1]["tick"], "end_reason": "call_ended",
            "topic": "emergency", "subject": f"911 call: {str(call.get('type') or '').replace('_', ' ')}",
            "history": history, "interaction_tags": ["emergency_call"]}
    from systems import conversation_archive as CA
    entry = CA.archive(world, conv)
    if entry:
        # an official call: no reading of it into feelings, issues and rumours between caller and dispatcher
        q = world.get("_conv_tag_queue") or []
        if entry["id"] in q:
            q.remove(entry["id"])
        entry["tags"] = {"subject": conv["subject"], "tone": "urgent", "topic_tags": ["emergency", "911"]}
        entry["subject"], entry["tone"] = conv["subject"], "urgent"
        CA._refresh_logs(world, entry)
        call["conversation_id"] = entry["id"]
    return entry


def sweep(world, entry=None):
    pending = world.get("_pending_911") or []
    if not pending:
        return
    from systems import bg_llm
    calls = {c["id"]: c for c in world.get("calls") or []}
    for cid in list(pending):
        call = calls.get(cid)
        if not call:
            pending.remove(cid)
            continue
        ready, lines = bg_llm.take(f"911:{cid}")
        if not ready:
            if world.get("tick", 0) - (call.get("tick") or 0) < 1800:
                continue
            lines = None                                 # it's been too long: write it plainly
        try:
            keep(world, call, lines or fallback(call.get("_transcript_req") or request(
                world, (world.get("characters") or {}).get(call.get("caller")) or {"id": call.get("caller")}, call)))
        except Exception as exc:                         # noqa: BLE001
            print(f"[emergency_calls] keep: {exc!r}")
        call.pop("_transcript_req", None)
        pending.remove(cid)


_scheduler.register_recurring(OWNER, sweep, SWEEP_S, offset=2)
