"""
systems/conversation_disclosure.py -- what a character keeps to themselves in a conversation, and what they might let
slip to the right person (design doc, "Selective disclosure").

    plan(c, other, world, depth)  -> {"wont_mention": [str], "cover": [str], "might_confide": str | None}
    reveal(world, teller, listener, what)   a disclosure the conversation's reader noticed -> the secret it matches
                                            is known to the listener (systems/secrets.py)

What fills it:
  - secrets (c["secrets"], systems/secrets.py / secret_keeping.py): kept from the people they are hidden from (with
    the cover story they tell them), never mentioned to anyone who doesn't know -- unless trust, personality and how
    deep the conversation goes make it something they might confide;
  - active lies (c["active_lies"], the off-grid private events seed these): the truth stays hidden, the story is what
    they stick to if it comes up.
"""

import random
import re
from systems.build_up import leans

OPEN = {"open", "honest", "emotional", "sensitive", "romantic", "trusting", "talkative", "naive"}
CLOSED = {"secretive", "reserved", "private", "guarded", "shy", "aloof", "paranoid", "introverted", "cautious"}
_STOP = {"the", "and", "with", "about", "that", "this", "have", "been", "from", "their", "they", "them", "secret",
         "keeping", "told", "tell", "some", "into", "just", "really"}


def _words(text):
    return {w for w in re.findall(r"[a-z]{4,}", str(text or "").lower()) if w not in _STOP}


def _traits(c):
    return set(c.get("traits") or []) | set(c.get("personality_traits") or [])


def _short(text, n=90):
    t = str(text or "").strip().rstrip(".")
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "..."


def _what(secret):
    return _short(secret.get("label") or secret.get("content"))


def openness(c, other):
    """0-1: how ready c is to tell other something private."""
    rel = (c.get("relationships") or {}).get(other.get("id")) or {}
    trust = float(rel.get("trust") or 0) / 100.0
    comfort = float(rel.get("comfort") or 0) / 100.0
    t = _traits(c)
    o = 0.6 * trust + 0.2 * comfort + (0.15 if t & OPEN else 0) - (0.2 if t & CLOSED else 0)
    if rel.get("kinship") in ("spouse", "partner") or c.get("partner_id") == other.get("id"):
        o += 0.1
    if float(rel.get("resentment") or 0) >= 40:
        o -= 0.2
    return max(0.0, min(1.0, o))


def plan(c, other, world, depth=1, rng=None):
    oid = other.get("id")
    wont, cover, confide = [], [], []
    op = openness(c, other)
    for s in c.get("secrets") or []:
        if not isinstance(s, dict) or s.get("status") == "revealed":
            continue
        if oid in (s.get("known_by") or []):
            continue                                      # nothing to hide from someone who knows
        if oid in (s.get("subject_ids") or []):
            wont.append(_what(s))                         # never to the person it's about
            continue
        dt = (s.get("deception_targets") or {}).get(oid)
        if dt is not None:
            wont.append(_what(s))
            lie = dt.get("active_lie") or s.get("preferred_lie")
            if lie:
                cover.append(_short(lie, 110))
            continue
        sev = float(s.get("severity") or 0.5)
        if depth >= 2 and sev <= op - 0.1:
            confide.append((sev, _what(s)))
        else:
            wont.append(_what(s))
    for lie in (c.get("active_lies") or [])[-6:]:
        if not isinstance(lie, dict) or lie.get("detected"):
            continue
        told = lie.get("told_to") or []
        if told and oid not in told and lie.get("source") != "offgrid_private":
            continue
        if lie.get("actual_truth"):
            wont.append(_short(lie["actual_truth"]))
        if lie.get("lie_text"):
            cover.append(_short(lie["lie_text"], 110))
    out = {"wont_mention": list(dict.fromkeys(wont))[:3], "cover": list(dict.fromkeys(cover))[:2],
           "might_confide": None}
    if confide and depth >= 2:
        rng = rng or random.Random(f"{c.get('id')}:{oid}:{int(world.get('tick', 0)) // 3600}:confide")
        chance = 0.25 + 0.25 * (depth - 2) + 0.3 * op
        if leans(chance):
            out["might_confide"] = sorted(confide)[0][1]
    return out


def match(c, what):
    """The secret of c's that a reported disclosure is about (most words in common), or None."""
    want = _words(what)
    if not want:
        return None
    best, score = None, 0
    for s in c.get("secrets") or []:
        if not isinstance(s, dict):
            continue
        have = _words(s.get("content")) | _words(s.get("label"))
        n = len(want & have)
        if n > score and n >= max(1, min(len(want), len(have)) // 2):
            best, score = s, n
    return best


def reveal(world, teller, listener, what):
    """The reader says teller opened up to listener about `what`: the matching secret is now known to them.
    Returns the secret, or None when it wasn't one of theirs."""
    s = match(teller, what)
    if not s:
        return None
    try:
        from systems.secrets import reveal_secret
        reveal_secret(s, listener["id"], world, method="told")
    except Exception as exc:                              # noqa: BLE001
        print(f"[disclosure] {exc!r}")
        return None
    return s
