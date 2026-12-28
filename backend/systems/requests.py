"""
systems/requests.py -- asked to do something: comply, refuse, give an excuse, or say yes and not mean it.

The user, 2026-12-15: "Pamela asked Grandpa to go wash his hands. Then both got stuck idling -- here I believe grandpa
should have to make a choice, comply, refuse, excuse or lie (false comply), whatever the case he should respond and the
choice he made should be stated somewhere, especially if he chooses to lie".

Before: a request made in conversation ("you need to go wash those hands") was recorded nowhere unless it was turned
into an agreement, so nothing came of it.

  FOUND   the conversation tagger (llm/conversation_tags.py "requests") lists what one asked another to do now or soon,
          and what the asked one said back on the face of it (yes / no / an excuse / unclear) -- social/discourse.py
          calls on_tagged()
  DECIDED decide(): the asked one's real choice --
            comply        they'll do it
            false_comply  they say yes (or nothing) and don't mean it -- a LIE, recorded as one (active_lies) and shown
            refuse        a plain no
            excuse        a no with a reason ("I already did", "later")
          A "yes" is honest unless they lean that way (dishonest, stubborn, rebellious, lazy, defiant; they don't respect
          or like the asker much); an unclear answer is chosen by the same leanings, and by whether the asker is in
          charge of them.
  DONE    comply / false_comply: a one-off agreement between them (social/contracts.py) that the asker sees -- so it's
          kept by doing it (wash_hands...) or missed, and a missed one is noticed. A false one is marked on the term
          (false_comply_by): the asked one never plans to do it (systems/agreements.py makes no task of it for them).
          refuse / excuse: the asker remembers it ("Daniel refused to wash his hands"), and is irked.
  STATED  c["requests_log"] on both (who, what, the choice, what was said), newest last; the inspector's Status tab
          lists them, a lie marked as one.
"""

import random
import re

LOG_KEPT = 20
DUE_S = 3600                  # a request is for now: not done within the hour, it's not done
CHOICES = ("comply", "false_comply", "refuse", "excuse")
DEFIANT = {"dishonest", "deceptive", "manipulative", "stubborn", "rebellious", "defiant", "lazy", "nonconformist",
           "low_self_control", "contrarian", "arrogant", "proud"}
DUTIFUL = {"conformist", "loyal", "polite", "responsible", "conscientious", "disciplined", "obedient", "agreeable",
           "fair", "tactful", "honest", "organized"}
LIARS = {"dishonest", "deceptive", "manipulative", "sneaky"}


def _traits(c):
    return {str(t).lower() for t in list(c.get("traits") or []) + list(c.get("personality_traits") or [])}


def decide(c, asker, what, answer, world, rng=random):
    """(choice, said) for c, asked by asker to do `what`; `answer` is what they said on the face of it."""
    t = _traits(c)
    rel = (c.get("relationships") or {}).get(asker.get("id")) or {}
    respect = float(rel.get("respect", 50) or 50)
    hostility = float(rel.get("hostility", 0) or 0) + float(rel.get("resentment", 0) or 0)
    try:
        from systems.family_roles import in_charge_of
        boss = in_charge_of(world, asker, c)
    except Exception:                                    # noqa: BLE001
        boss = False
    defiance = 0.15 + 0.12 * len(t & DEFIANT) - 0.08 * len(t & DUTIFUL) + (50 - respect) / 250 + hostility / 300
    defiance -= 0.15 if boss else 0
    defiance = max(0.02, min(0.85, defiance))
    lies = 0.3 + 0.3 * len(t & LIARS) - (0.2 if "honest" in t else 0)
    a = str(answer or "unclear").lower()
    if a == "yes":
        if defiance * (0.7 + 0.6 * lies) >= 0.5:                 # said yes, doesn't mean it
            return "false_comply", "yes"
        return "comply", "yes"
    if a == "no":
        return "refuse", "no"
    if a == "excuse":
        return "excuse", "an excuse"
    defiance += (float(c.get("stress") or 0) - 40) / 400  # worn out: sooner no
    if defiance < 0.4:
        return "comply", "yes"
    if lies >= 0.5:
        return "false_comply", "yes"
    return ("refuse", "no") if hostility >= 40 or t & {"defiant", "rebellious", "arrogant", "outspoken", "stubborn"} else ("excuse", "an excuse")


def _log(c, entry):
    log = c.setdefault("requests_log", [])
    log.append(entry)
    del log[:-LOG_KEPT]


def _first(c):
    return c.get("first_name") or (c.get("name") or "someone").split(" ")[0]


def handle(world, asker, asked, what, answer="unclear", said=None, conversation_id=None, rng=random):
    """One request: decided, stated on both, and acted on. Returns the choice."""
    tick = world.get("tick", 0)
    choice, face = decide(asked, asker, what, answer, world, rng)
    entry = {"tick": tick, "by": asker["id"], "by_name": asker.get("name"), "to": asked["id"], "to_name": asked.get("name"),
             "what": what, "choice": choice, "said": said or face, "conversation_id": conversation_id}
    _log(asked, dict(entry, dir="in"))
    _log(asker, dict(entry, dir="out", choice=("comply" if choice == "false_comply" else choice)))  # the asker can't tell
    if choice in ("comply", "false_comply"):
        try:
            from social import contracts as K
            term = {"responsible_party": asked["id"], "obligation": what, "frequency": None, "asked_by": asker["id"],
                    "importance": 3, "lapse_s": DUE_S}
            if choice == "false_comply":
                term["false_comply_by"] = asked["id"]
            k = K.create(world, [asker["id"], asked["id"]], [term], title=f"{_first(asker)} asked: {what}"[:80],
                         created_by=asker["id"], conversation_id=conversation_id)
            if k:
                entry["contract_id"] = k["id"]
                asked["requests_log"][-1]["contract_id"] = k["id"]
                for t in k.get("terms") or []:
                    t["lapse_s"] = DUE_S
                    if choice == "false_comply":
                        t["false_comply_by"] = asked["id"]
        except Exception as exc:                          # noqa: BLE001
            print(f"[requests] agreement: {exc!r}")
        if choice == "false_comply":
            try:
                from systems.excuses import _record_lie
                _record_lie(asked, "request", f"said yes when asked: {what}", f"doesn't mean to do it: {what}", asker["id"], world)
            except Exception as exc:                      # noqa: BLE001
                print(f"[requests] lie: {exc!r}")
            _know(asked, f"{_first(asker)} asked you to {what}. You said you would -- but you've no intention of doing it.")
        else:
            _know(asked, f"{_first(asker)} asked you to {what}, and you said you would. Do it.")
    else:
        _know(asked, f"{_first(asker)} asked you to {what} and you {'said no' if choice == 'refuse' else 'made an excuse'}.")
        _know(asker, f"You asked {_first(asked)} to {what} and they {'refused' if choice == 'refuse' else 'made an excuse'}.")
        try:
            from brain.memory import store_memory
            store_memory(asker, f"I asked {asked.get('name')} to {what} and they "
                                f"{'refused' if choice == 'refuse' else 'made an excuse'}.", importance=0.35,
                         tags=["request", choice], tick=tick, source="heard", people=[asked["id"]])
            rel = (asker.setdefault("relationships", {})).setdefault(asked["id"], {})
            rel["resentment"] = min(100.0, float(rel.get("resentment", 0) or 0) + (4 if choice == "refuse" else 2))
        except Exception as exc:                          # noqa: BLE001
            print(f"[requests] refused: {exc!r}")
    return choice


def _know(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def on_tagged(world, tags_requests, pid, conversation_id=None):
    """social/discourse.py: the requests the tagger found in a finished conversation."""
    from social.contracts import is_nothing
    chars = world.get("characters") or {}
    out = []
    for r in tags_requests or []:
        asker, asked = chars.get(pid(r.get("asked_by"))), chars.get(pid(r.get("asked")))
        if not asker or not asked or asker is asked or is_nothing(r.get("what")):
            continue
        what = re.sub(r"^to\s+", "", str(r["what"]).strip(), flags=re.I) or r["what"]        # "to listen to her"
        out.append(handle(world, asker, asked, what, r.get("answer") or "unclear", r.get("answer_said"),
                          conversation_id))
    return out


def on_lapsed(world, asked, a):
    """systems/agreements.py: something they said they'd do for the asker wasn't done in time. The asker notices --
    and if it was a "yes" never meant, the lie can come out."""
    asker = (world.get("characters") or {}).get(a.get("asked_by"))
    if not asker:
        return
    tick = world.get("tick", 0)
    for e in reversed(asked.get("requests_log") or []):
        if e.get("contract_id") == a.get("contract_id"):
            e["outcome"] = "not done"
            break
    rel = asker.setdefault("relationships", {}).setdefault(asked["id"], {})
    rel["resentment"] = min(100.0, float(rel.get("resentment", 0) or 0) + (6 if a.get("false_comply") else 3))
    _know(asker, f"{_first(asked)} said they'd {a['obligation']} -- and didn't.")
    try:
        from brain.memory import store_memory
        store_memory(asker, f"{asked.get('name')} said they'd {a['obligation']}, and didn't.", importance=0.4,
                     tags=["request", "broken_promise"], tick=tick, source="observed", people=[asked["id"]])
        if a.get("false_comply"):
            for lie in reversed(asked.get("active_lies") or []):
                if lie.get("question_type") == "request" and asker["id"] in (lie.get("told_to") or []) \
                        and a["obligation"] in str(lie.get("lie_text")):
                    lie["suspected"] = True
                    break
        from systems.grievances import add_grievance
        add_grievance(asker, asked["id"], "broken_promise", world,
                      details={"what": a["obligation"], "contract_id": a.get("contract_id")})
    except Exception as exc:                              # noqa: BLE001
        print(f"[requests] lapsed: {exc!r}")
