"""
systems/conversation_archive.py

Every conversation, kept as its own record -- and what it was about, read by the AI.

A conversation is one sitting: one talk in person or one call, start to end. It is never resumed later -- the next
talk between the same people is a new conversation (brain/conversations.py used to fold every talk between the same
people into one running thread, which read like one endless conversation). It ends when it is settled, when it has
gone on long enough (systems/conversation_outcome.py), when someone leaves, or when someone stops answering.

Each finished conversation becomes:

    world["conversation_archive"][conv id] = {
        "id", "participants", "names", "initiator", "medium", "started_tick", "ended_tick", "end_reason",
        "lines": [{tick, speaker, utterance, speech_act}],
        "tags": None | the AI's reading (llm/conversation_tags.py),
        "subject", "topic_tags", "interaction_tags", "tone", "issue_ids", "confrontation_id", "contract_ids",
    }

and an entry of the same shape in each participant's c["conversation_log"] (what the Inspector's Conversations tab
lists, filterable by person).

The tags come from the AI (llm/conversation_tags.py, on a bg_llm worker), and what they add up to is applied by
social/discourse.py: the subject, topic and interaction tags and tone; the issues it raised or carried on, with each
person's position (social/issues.py); how a confrontation in it ended (social/confrontations.py); an agreement made,
renegotiated or broken (social/contracts.py); how the opener's approach was received (social/initiative.py); what each
now makes of the other (social/standing.py); and what was said about people who weren't there (social/rumours.py).
No programmatic fallback: an untagged conversation is tried again (up to TAG_TRIES times).
"""

from core import scheduler

ARCHIVE_CAP = 3000
LOG_CAP = 60
TAG_TRIES = 3
SERVICE_EVERY = 5
EARLIER_SHOWN = 5



# =========================================================
# ARCHIVING
# =========================================================

def archive(world, conv):
    """A conversation has ended: keep it, give each participant their copy, and queue it for tagging."""
    if isinstance(conv.get("plan"), dict) and not conv["plan"].get("closed"):
        try:                                   # ended some other way (walked off, lost interest): close its plan first,
            from systems.talk_scripts import close_plan_for   # so the archive gets what the conversation changed
            close_plan_for(world, conv)
        except Exception as exc:               # noqa: BLE001
            print(f"[conversation_archive] plan: {exc!r}")
    chars = world.get("characters") or {}
    lines = [{"tick": h.get("tick"), "speaker": h.get("speaker"), "utterance": h.get("utterance"),
              "speech_act": h.get("speech_act"),
              **({"conv_act": h["conv_act"]} if h.get("conv_act") else {})}      # systems/conversation_acts.py
             for h in conv.get("history") or [] if h.get("utterance")]
    participants = [p for p in conv.get("participants") or [] if p in chars]
    if not lines or len(participants) < 2:
        return None
    if len(lines) >= 2 and (conv.get("medium") or "in_person") == "in_person":
        try:                                   # what else they wanted with each other waits a while
            from systems.conversation_motivation import rest_with   # (conversation_motivation.py::rest_with)
            for p in participants:
                for q in participants:
                    if p != q:
                        rest_with(chars[p], world, q)
        except Exception as exc:               # noqa: BLE001
            print(f"[conversation_archive] rest: {exc!r}")
    try:                                       # someone low who was heard feels better for it (systems/self_pity.py)
        from systems.self_pity import talked
        talked(world, conv, lines, participants)
    except Exception as exc:                   # noqa: BLE001
        print(f"[conversation_archive] self-pity: {exc!r}")
    try:                                       # a real talk or small talk: loneliness (systems/meters.py)
        from systems.meters import talked as company
        company(world, conv, lines, participants)
    except Exception as exc:                   # noqa: BLE001
        print(f"[conversation_archive] meters: {exc!r}")
    if len({l.get("speaker") for l in lines}) == 1:
        # Nobody answered (the user, 2026-11-28: "when we don't get a response on the initial conversation request,
        # don't include those one-liner conversations under conversations -- just make a note you were ignored in
        # memory"). Counted for conversation health, not kept as a conversation.
        try:
            from systems.conversation_health import note
            note(world, {"id": conv["id"], "participants": participants, "lines": lines,
                         "initiator": lines[0].get("speaker"), "medium": conv.get("medium", "in_person"),
                         "end_reason": conv.get("end_reason")})
        except Exception as exc:                   # noqa: BLE001
            print(f"[conversation_archive] health: {exc!r}")
        note_unanswered(world, conv, lines, participants)
        return None
    try:                                       # to the bottom of their lists of what they like to talk about, and what follows
        from systems.topic_lists import finished
        finished(world, conv, participants, lines)
    except Exception as exc:                   # noqa: BLE001
        print(f"[conversation_archive] topic lists: {exc!r}")
    entry = {
        "id": conv["id"], "participants": participants,
        "names": {p: chars[p].get("name") for p in participants},
        "initiator": lines[0].get("speaker"),
        "medium": conv.get("medium", "in_person"),
        "started_tick": conv.get("started_at"), "ended_tick": conv.get("last_update"),
        "end_reason": conv.get("end_reason"),
        "purpose": dict(conv.get("purpose") or {}) if conv.get("purpose") else None,
        "outcome": dict(conv.get("outcome") or {}) if conv.get("outcome") else None,
        "resolution": dict(conv.get("resolution") or {
            "status": conv.get("end_reason") or "unfinished",
            "verdict": None,
        }),
        "conversation_plans": list(conv.get("conversation_plans") or []),
        "topic": conv.get("topic"), "subject": conv.get("subject"),
        **({"talk": {k: v for k, v in conv["talk"].items() if k != "done"}} if conv.get("talk") else {}),
        "lines": lines, "tags": None, "tag_tries": 0,
        "target_id": conv.get("target_id"), "location_id": conv.get("location_id"),
        "interaction_tags": list(conv.get("interaction_tags") or []),
        "issue_ids": list(conv.get("related_issue_ids") or []),
        "confrontation_id": conv.get("related_confrontation_id"), "contract_ids": [],
        "status": "completed",
        # why each of them was in it, the topic, depth, moves and what it changed (talk_scripts.py, the doc's plan)
        **({"plan": dict(conv["plan"]), "consequences": list(conv["plan"].get("consequences") or [])}
           if isinstance(conv.get("plan"), dict) else {}),
    }
    store = world.setdefault("conversation_archive", {})
    store[entry["id"]] = entry
    try:                                       # was it two people talking, or one talking at the other?
        from systems.conversation_health import note
        note(world, entry)
    except Exception as exc:                   # noqa: BLE001
        print(f"[conversation_archive] health: {exc!r}")
    try:                                       # did someone walk off in the middle of it? (systems/walkout.py)
        from systems.walkout import note as _walkout_note
        _walkout_note(world, conv, entry)
    except Exception as exc:                   # noqa: BLE001
        print(f"[conversation_archive] walkout: {exc!r}")
    try:                                       # what others caught of it, judged once it has been read (_judge)
        from systems.impressions import take_overheard
        got = take_overheard(world, entry["id"], participants)
        if got:
            entry["overheard"] = got
    except Exception as exc:                   # noqa: BLE001
        print(f"[conversation_archive] impressions: {exc!r}")
    if len(store) > ARCHIVE_CAP:
        for old in sorted(store, key=lambda k: store[k].get("ended_tick") or 0)[:len(store) - ARCHIVE_CAP]:
            store.pop(old, None)
    for pid in participants:
        _to_log(chars[pid], entry)
    world.setdefault("_conv_tag_queue", []).append(entry["id"])
    from core.flow import wake_duty
    wake_duty(world, "convtags")
    return entry


def note_unanswered(world, conv, lines, participants):
    """What the one who spoke remembers of it: that they weren't answered (the memory the first line wrote, rewritten;
    or a new one)."""
    chars = world.get("characters") or {}
    who = lines[0].get("speaker")
    c = chars.get(who)
    if not c:
        return None
    others = [p for p in participants if p != who]
    names = " and ".join((chars.get(p) or {}).get("name", p).split(" ")[0] for p in others) or "them"
    said = str(lines[0].get("utterance") or "").strip()
    said = said if len(said) <= 120 else said[:117].rsplit(" ", 1)[0] + "..."
    how = {"call": "called", "text": "texted", "email": "emailed"}.get(conv.get("medium"), "said to")
    text = (f"I {how} {names}" + (f': "{said}"' if said else "") + f" -- {'no answer' if len(lines) == 1 else 'they never answered'}.")
    mem = next((m for m in reversed(c.get("memories") or []) if m.get("conv_id") == conv.get("id")), None)
    if mem is not None:
        mem["text"] = text
        mem["tags"] = list(dict.fromkeys(list(mem.get("tags") or []) + ["ignored"]))
        return mem
    from brain.memory import store_memory
    return store_memory(c, text, 0.4, ["conversation", "ignored"], tick=world.get("tick", 0), people=others,
                        conv_id=conv.get("id"))


def unarchive(world, conv_id):
    """A conversation that turned out not to be over (it was picked up again within the minute)."""
    store = world.get("conversation_archive") or {}
    entry = store.pop(conv_id, None)
    if not entry:
        return
    from systems.impressions import give_back
    give_back(world, conv_id, entry.get("overheard"))
    for pid in entry.get("participants") or []:
        c = (world.get("characters") or {}).get(pid)
        if c:
            c["conversation_log"] = [e for e in c.get("conversation_log") or [] if e.get("id", e.get("conv_id")) != conv_id]
    world["_conv_tag_queue"] = [x for x in world.get("_conv_tag_queue") or [] if x != conv_id]


def _log_copy(entry, me):
    return {k: entry.get(k) for k in ("id", "participants", "names", "initiator", "medium", "started_tick",
                                       "ended_tick", "end_reason", "topic", "subject", "lines", "tags", "status",
                                       "issue_ids", "confrontation_id", "contract_ids", "interaction_tags", "tone",
                                       "target_id", "location_id")} | {
        "conv_id": entry["id"],
        "with": [{"id": p, "name": entry["names"].get(p)} for p in entry["participants"] if p != me]}


def _to_log(c, entry):
    log = [e for e in c.get("conversation_log") or [] if not e.get("conv_ids") or len(e.get("conv_ids")) <= 1]
    log = [e for e in log if e.get("id", e.get("conv_id")) != entry["id"]]
    log.append(_log_copy(entry, c["id"]))
    log.sort(key=lambda e: e.get("ended_tick") or 0)
    c["conversation_log"] = trim_log(log)


REMOTE_LOG_CAP = 30


def trim_log(log, cap=None):
    """The last `cap` in-person conversations and, kept apart, the last REMOTE_LOG_CAP calls, texts and emails --
    live 2026-12-10 a busy household's talk pushed every call and text out of a single shared cap, and the Comms tab
    was empty."""
    cap = cap or LOG_CAP
    remote = [e for e in log if (e.get("medium") or "in_person") != "in_person"]
    near = [e for e in log if (e.get("medium") or "in_person") == "in_person"]
    keep = {id(e) for e in near[-cap:] + remote[-REMOTE_LOG_CAP:]}
    return [e for e in log if id(e) in keep]


def _refresh_logs(world, entry):
    chars = world.get("characters") or {}
    for pid in entry["participants"]:
        c = chars.get(pid)
        if not c:
            continue
        for i, e in enumerate(c.get("conversation_log") or []):
            if e.get("id", e.get("conv_id")) == entry["id"]:
                c["conversation_log"][i] = _log_copy(entry, pid)


def earlier_between(world, entry, limit=EARLIER_SHOWN):
    pair = set(entry["participants"])
    store = world.get("conversation_archive") or {}
    found = [e for e in store.values() if e["id"] != entry["id"] and set(e["participants"]) == pair
             and (e.get("ended_tick") or 0) <= (entry.get("started_tick") or 0)]
    found.sort(key=lambda e: -(e.get("ended_tick") or 0))
    return found[:limit]


# =========================================================
# TAGGING (the AI reads it)
# =========================================================

def _transcript(entry):
    return "\n".join(f"{entry['names'].get(l['speaker'], l['speaker'])}: {l['utterance']}" for l in entry["lines"])


def _tags_that_matter(world):
    from systems.belief_bias import tags_that_matter
    return tags_that_matter(world)


def _service(world, timer=None):
    from systems import bg_llm
    from llm.conversation_tags import tag
    queue = world.get("_conv_tag_queue") or []
    store = world.get("conversation_archive") or {}
    keep = []
    for cid in queue:
        entry = store.get(cid)
        if not entry or entry.get("tags"):
            continue
        key = f"convtag:{cid}"
        ready, result = bg_llm.take(key)
        if ready:
            if result:
                apply_tags(world, entry, result)
                continue
            entry["tag_tries"] = entry.get("tag_tries", 0) + 1
            if entry["tag_tries"] >= TAG_TRIES:
                _judge(world, entry, None)
                continue                              # the model couldn't read it; left untagged
        try:                                          # CPL: nothing the structure doesn't already say (cpl/record.py)
            from cpl import record as _cpl_record
            if _cpl_record.skippable(world, cid):
                apply_tags(world, entry, _cpl_record.minimal_tags(world, cid))
                continue
        except Exception as exc:
            print(f"[conversation_archive] cpl skip check failed: {exc!r}")
        if not bg_llm.is_pending(key):
            earlier = [{"id": e["id"], "subject": (e.get("tags") or {}).get("subject"),
                        "when": e.get("ended_tick")} for e in earlier_between(world, entry)]
            from social.discourse import context_for_reader
            bg_llm.submit(key, tag, _transcript(entry), list(entry["names"].values()), earlier,
                          {**(context_for_reader(world, entry) or {}), "tags_that_matter": _tags_that_matter(world)})
        keep.append(cid)
    world["_conv_tag_queue"] = keep[-200:]


def apply_tags(world, entry, tags):
    """The AI's reading of the conversation: kept on the record, and what it adds up to applied
    (social/discourse.py: issues and positions, the confrontation's outcome, agreements, initiative, standing,
    rumours)."""
    entry["tags"] = tags
    from social.discourse import after
    after(world, entry, tags)
    try:                                       # threads, depth, confidences, shared interests
        from systems.conversation_consequences import after_reading
        after_reading(world, entry, tags)
    except Exception as exc:                   # noqa: BLE001
        print(f"[conversation_archive] consequences: {exc!r}")
    try:                                       # larger decisions that were suggested, supported or doubted
        from systems.pending_choices import after_reading as choices
        choices(world, entry, tags)
    except Exception as exc:                   # noqa: BLE001
        print(f"[conversation_archive] choices: {exc!r}")
    try:                                       # what it was about, into each pair's topic memory (systems/catch_up.py)
        from systems.catch_up import on_conversation_read
        on_conversation_read(world, entry)
    except Exception as exc:                   # noqa: BLE001
        print(f"[conversation_archive] topics: {exc!r}")
    _rewrite_memories(world, entry, tags)
    _refresh_logs(world, entry)
    _judge(world, entry, tags)


def _judge(world, entry, tags):
    """What impression did it leave on each of them, and on whoever overheard it? (systems/impressions.py) After the reading,
    since what someone believes goes by what it was about."""
    try:
        from systems.impressions import tags_of, talked
        talked(world, entry, entry.get("lines") or [], entry.get("participants") or [], tags_of(entry, tags), entry.pop("overheard", None))
    except Exception as exc:                   # noqa: BLE001
        print(f"[conversation_archive] impressions: {exc!r}")


def _rewrite_memories(world, entry, tags):
    """The one memory each person wrote of this talk (brain/conversations.py) said only who it was with and their
    first line; now that the AI has read the whole thing, say what it was about."""
    subject = (tags.get("subject") or "").strip()
    if not subject:
        return
    chars = world.get("characters") or {}
    opening = (tags.get("opening") or "").replace("_", " ")
    for pid in entry.get("participants") or []:
        c = chars.get(pid)
        if not c:
            continue
        names = " and ".join(entry["names"].get(o) or "someone" for o in entry["participants"] if o != pid)
        medium = " on the phone" if entry.get("medium") == "phone" else ""
        if entry.get("initiator") == pid:
            how = f", I opened with {opening}" if opening and opening != "small talk" else ""
        else:
            how = f", they opened with {opening}" if opening and opening != "small talk" else ""
        text = f"Talked with {names}{medium} about {subject}{how}."
        for m in c.get("memories") or []:
            if m.get("conv_id") == entry["id"] and str(m.get("text", "")).startswith("Talked with"):
                from systems.dialogue_memory import render
                render(m, base=text)                   # keeps the lines quoted word for word (dialogue_memory.py)
                m.setdefault("tags", []).append(subject)


# (scheduled from core/flow.py)
