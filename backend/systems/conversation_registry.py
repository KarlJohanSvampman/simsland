"""
systems/conversation_registry.py -- the conversation registries (simulations/<sim>/conversation_*.json), loaded and
cached until the file changes.

    topics()       {topic_id: {...}}          conversation_topics.json
    intentions()   {intention_id: {...}}      conversation_intentions.json
    moves()        {move: description}        conversation_intentions.json "moves"
    patterns()     [{...}]                    conversation_patterns.json

Design: the "Conversation intentions, threads and moves" doc (2026-12-01). The sim decides why, what and how; the AI
writes the words.
"""

import json
import os

from core.definitions import BASE

# the doc's type names -> the act names systems/conversation_acts.py uses
TYPE_TO_ACT = {"suggestion": "suggest", "critique": "criticism", "negotiate": "negotiate"}

_cache = {}


def _load(name, key, default, sim_id="default"):
    p = BASE / sim_id / name
    try:
        mtime = os.path.getmtime(p)
    except OSError:
        return default
    hit = _cache.get((sim_id, name))
    if hit and hit[0] == mtime:
        return hit[1].get(key, default)
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f) or {}
    except (OSError, ValueError) as exc:
        print(f"[conversation_registry] {p}: {exc!r}")
        data = {}
    _cache[(sim_id, name)] = (mtime, data)
    return data.get(key, default)


def topics():
    return _load("conversation_topics.json", "topics", {})


def intentions():
    return _load("conversation_intentions.json", "intentions", {})


def moves():
    return _load("conversation_intentions.json", "moves", {})


def patterns():
    return _load("conversation_patterns.json", "patterns", [])


def act_of(type_name):
    """A topic's type name ("suggestion", "share.news") as a conversation act ("suggest", "share")."""
    base = str(type_name or "").split(".")[0]
    return TYPE_TO_ACT.get(base, base)
