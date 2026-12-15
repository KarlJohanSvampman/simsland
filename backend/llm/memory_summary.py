"""
llm/memory_summary.py -- the two model calls behind systems/memory_consolidation.py, as plain blocking functions for a
bg_llm worker (they used to run on the tick thread, froze the sim for up to 3 s and were cut off there).

    summarize_blocking(char_id, lines)      one short first-person paragraph for an hour of memories, or None
    condense_trip_blocking(char_id, lines)  a tag-like phrase for one trip's departure + arrival notes, or None
"""

from llm.llm_client import call_llm_safe
from llm.llm_gate import run_llm_call, PRIORITY_BACKGROUND

SUMMARY_SYSTEM = ("Summarize the following hour of a character's raw memory log into ONE short paragraph (2-3 sentences), "
                  "first-person past tense, capturing the real highlights -- skip trivial/routine entries that don't add "
                  "anything.")
TRIP_SYSTEM = ("These two notes are about the same trip (leaving, and what happened). Combine them into ONE extremely short, "
               "tag-like phrase -- just the essential facts (where, how long, what happened) -- no more than about 10 words, "
               "no full sentence.")


def _ask(char_id, system, lines):
    if not lines:
        return None
    messages = [{"role": "system", "content": system}, {"role": "user", "content": "\n".join(lines)}]
    raw = run_llm_call(call_llm_safe(messages, char_id=char_id), priority=PRIORITY_BACKGROUND)
    return raw.strip() if isinstance(raw, str) and raw.strip() else None


def summarize_blocking(char_id, lines):
    return _ask(char_id, SUMMARY_SYSTEM, list(lines)[:60])


def condense_trip_blocking(char_id, lines):
    return _ask(char_id, TRIP_SYSTEM, list(lines))
