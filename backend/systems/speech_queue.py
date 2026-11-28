"""
systems/speech_queue.py -- what each person has still to say (the user, 2026-11-28: "each line is then assigned to a
queue on each person involved and shown after a delay, so we need a queue for spoken things").

A conversation written as a whole (systems/talk_scripts.py) puts every line on its speaker's queue, numbered in the
conversation's order; talk_scripts releases them one at a time, each after its delay, and drops the rest when the
conversation is cut short.

    world["speech_queue"][char_id] = [{"id", "conv_id", "seq", "speaker", "to", "text", "act", "medium", "kind"}]

kind: "ack" (the first answer to whoever started it) or "line".
"""

import itertools

_ids = itertools.count(1)


def _queues(world):
    return world.setdefault("speech_queue", {})


def push(world, speaker_id, conv_id, seq, to_id, text, act="smalltalk", medium="in_person", kind="line"):
    item = {"id": f"sq{world.get('tick', 0)}_{next(_ids)}", "conv_id": conv_id, "seq": int(seq), "speaker": speaker_id,
            "to": to_id, "text": str(text), "act": act or "smalltalk", "medium": medium, "kind": kind}
    q = _queues(world).setdefault(speaker_id, [])
    q.append(item)
    q.sort(key=lambda i: (i["conv_id"], i["seq"]))
    return item


def items(world, speaker_id, conv_id=None):
    return [i for i in (_queues(world).get(speaker_id) or []) if conv_id is None or i["conv_id"] == conv_id]


def find(world, conv_id, seq):
    """The queued line numbered `seq` in that conversation (whoever says it), or None."""
    for q in _queues(world).values():
        for i in q:
            if i["conv_id"] == conv_id and i["seq"] == seq:
                return i
    return None


def remove(world, item):
    q = _queues(world).get(item["speaker"]) or []
    if item in q:
        q.remove(item)
    if not q:
        _queues(world).pop(item["speaker"], None)


def drop_conversation(world, conv_id):
    """Everything still to be said in that conversation is dropped (it was cut short). How many lines went."""
    n = 0
    for cid in list(_queues(world)):
        q = _queues(world)[cid]
        keep = [i for i in q if i["conv_id"] != conv_id]
        n += len(q) - len(keep)
        if keep:
            _queues(world)[cid] = keep
        else:
            _queues(world).pop(cid, None)
    return n


def count(world, conv_id):
    return sum(1 for q in _queues(world).values() for i in q if i["conv_id"] == conv_id)
