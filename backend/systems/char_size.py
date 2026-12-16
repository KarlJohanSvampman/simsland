"""
systems/char_size.py -- keep a character's history from growing without end (live 2026-12-16: Anthony was 2.2 MB --
opinions 783 KB, relationships 204 KB, long-term memory 180 KB, the choice log 76 KB -- and every save rewrote all nine
characters, ~4 MB, about 0.75 s a save; reading a snapshot of the world for one inspector panel took seconds).

Run once at start (sim_loop._once_per_process) and daily. Nothing here is what a character is or knows now; it's the
long tail of history:
  opinions        small-talk "topics" go (brain/opinions.py no longer makes them); each stance's reasoning is cut to a
                  few lines; a topic keeps its last few stances; the topics touched longest ago go past 150
  choice_log      the list of options offered (60 names) is kept on the newest few decisions only
  long_term_memory  the newest LTM_KEPT hourly summaries
  relationships   the small per-person logs (_noted_log, envy_reminders) capped
"""

LTM_KEPT = 300                 # hourly summaries: about twelve days of them
CHOICE_OPTIONS_KEPT = 5
NOTED_KEPT = 12


def slim(c):
    """Returns the characters' bytes saved, roughly (number of things dropped)."""
    from brain import opinions as OP
    n = 0
    ops = c.get("opinions")
    if isinstance(ops, dict):
        for t in [t for t in ops if not OP.is_topic(t)]:
            del ops[t]
            n += 1
        for t, hist in ops.items():
            if isinstance(hist, list):
                if len(hist) > OP._OPINION_HISTORY_CAP:
                    del hist[:-OP._OPINION_HISTORY_CAP]
                for e in hist:
                    if isinstance(e, dict) and len(str(e.get("reasoning") or "")) > OP.REASONING_CHARS:
                        e["reasoning"] = str(e["reasoning"])[:OP.REASONING_CHARS]
                        n += 1
        n += OP.trim_topics(ops)
    log = c.get("choice_log")
    if isinstance(log, list):
        for e in log[:-CHOICE_OPTIONS_KEPT]:
            if isinstance(e, dict) and isinstance(e.get("options"), list):
                e["options"] = len(e["options"])              # how many there were
                n += 1
    ltm = c.get("long_term_memory")
    if isinstance(ltm, list) and len(ltm) > LTM_KEPT:
        n += len(ltm) - LTM_KEPT
        del ltm[:-LTM_KEPT]
    for rel in (c.get("relationships") or {}).values():
        if not isinstance(rel, dict):
            continue
        for k in ("_noted_log", "envy_reminders"):
            v = rel.get(k)
            if isinstance(v, list) and len(v) > NOTED_KEPT:
                n += len(v) - NOTED_KEPT
                del v[:-NOTED_KEPT]
    return n


def slim_all(world):
    total = 0
    for c in (world.get("characters") or {}).values():
        total += slim(c)
    if total:
        print(f"[char_size] trimmed {total} pieces of old history")
    return total
