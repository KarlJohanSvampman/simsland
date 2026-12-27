"""
llm/emergency_call.py -- the AI writes a 911 call (systems/emergency_calls.py).

write(req) runs on a bg_llm worker and returns [(speaker, line), ...] with speaker "dispatcher" or "caller", or None.
"""

from systems.states import mind
import re

from llm.llm_client import call_llm_safe


def _prompt(req):
    c = req["caller"]
    involved = "; ".join(req.get("involved") or []) or "nobody else named"
    detail = f"\nWhat happened, in more detail: {req['incident_detail']}" if req.get("incident_detail") else ""
    return f"""Write the transcript of a real 911 emergency call.

The caller: {c.get('name')}, age {c.get('age', '?')}, {c.get('role')} -- feeling {mind(c)}
(stress {c.get('stress')}/100). Traits: {', '.join(c.get('traits') or []) or '-'}.
Where they are: {req['where']}.
The emergency ({req.get('incident_type')}): {req.get('report')}{detail}
People involved: {involved}. Anyone hurt: {'yes' if req.get('injured') else 'not known'}.
The dispatcher will send {req['responder']}.

The dispatcher follows protocol: "911, what is your emergency?", the address/location, what is happening, whether
anyone is hurt or in danger, the caller's name and a callback, safety instructions for this kind of emergency, and that
help is on the way. The caller speaks like this person would in this state -- they may be panicked, short, confused or
calm -- and says only what they would know. 8 to 14 lines, alternating, starting with the dispatcher.

Write ONLY the lines, one per line, each starting with "DISPATCHER:" or "CALLER:". No narration, no stage directions."""


def parse(text):
    lines = []
    for raw in str(text or "").splitlines():
        m = re.match(r"\s*\**\s*(DISPATCHER|CALLER|OPERATOR)\s*\**\s*:\s*(.+)", raw, re.I)
        if m and m.group(2).strip():
            who = "caller" if m.group(1).upper() == "CALLER" else "dispatcher"
            lines.append((who, m.group(2).strip().strip('"')))
    return lines if len(lines) >= 4 and {w for w, _ in lines} == {"dispatcher", "caller"} else None


async def _generate(req):
    out = await call_llm_safe([{"role": "system", "content": "You write realistic emergency-call transcripts."},
                               {"role": "user", "content": _prompt(req)}],
                              char_id=None, max_tokens=900)
    if isinstance(out, dict):
        if out.get("error"):
            return None
        out = out.get("text") or out.get("content") or ""
    return parse(out)


def write(req):
    """Blocking; on a bg_llm worker."""
    from llm.llm_gate import run_llm_call, PRIORITY_BACKGROUND
    try:
        return run_llm_call(_generate(req), priority=PRIORITY_BACKGROUND)
    except Exception as exc:                             # noqa: BLE001
        print(f"[emergency_call] {exc!r}")
        return None
