"""
systems/memory_rollup.py -- keeps c["long_term_memory"] from growing without end.

Memory consolidation (systems/memory_consolidation.py) appends an hour's highlights, and every salient moment as it
was, to long-term memory -- and nothing ever took anything out: measured live 2026-12-02, 1,261 entries and 743 KB for
one character, 5 MB of a 16 MB world, re-sent whole to every gateway each time it grew. Now, once a day:

  - the newest KEEP_RECENT entries stay as they are;
  - so do the KEEP_IMPORTANT most important older ones (importance >= IMPORTANT, or a milestone-like tag) -- the
    things a person would still remember in detail;
  - the rest of the older entries are rolled into one entry per sim day ("day_summary"): the first sentence of the
    day's most important entries, joined;
  - day summaries older than WEEKS_AFTER_DAYS are rolled again, into one entry per week ("week_summary").

The roll-up keeps the people, tags and topics of what it folds, so recall by keyword or topic (brain/memory.py,
systems/conversation_topics.py) still finds the day, just with less detail. No AI call: it's bookkeeping.

    roll_up(c, now_tick) -> how many entries it removed
"""

import re

from core import scheduler

DAY = 86400
WEEK = 7 * DAY
KEEP_RECENT = 250
KEEP_IMPORTANT = 60
IMPORTANT = 0.85
MILESTONE_TAGS = {"milestone", "achievement", "trauma", "first", "wedding", "birth", "death", "breakup", "proposal",
                  "promotion", "fired", "moved"}
WEEKS_AFTER_DAYS = 21
SLACK = 40                    # don't bother until it's this many over
PER_ROLLUP = 6                # sentences kept per day / week
SENTENCE = 140                # characters per sentence, at most


def _imp(m):
    try:
        return float(m.get("importance") or 0)
    except (TypeError, ValueError):
        return 0.0


def _keeper(m):
    tags = {str(t).lower() for t in m.get("tags") or []}
    return _imp(m) >= IMPORTANT or bool(tags & MILESTONE_TAGS)


def _first_sentence(text):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    m = re.match(r"(.+?[.!?])(\s|$)", t)
    s = m.group(1) if m else t
    return s if len(s) <= SENTENCE else s[:SENTENCE].rsplit(" ", 1)[0] + "..."


def _fold(entries, bucket_ticks, tag, label):
    """One entry per bucket of `bucket_ticks`: the most important entries' first sentences, in time order."""
    buckets = {}
    for m in entries:
        buckets.setdefault(int(m.get("tick") or 0) // bucket_ticks, []).append(m)
    out = []
    for b, ms in sorted(buckets.items()):
        best = sorted(ms, key=lambda m: -_imp(m))[:PER_ROLLUP]
        best.sort(key=lambda m: m.get("tick") or 0)
        seen, parts = set(), []
        for m in best:
            s = _first_sentence(m.get("text") or m.get("content"))
            if s and s.lower() not in seen:
                seen.add(s.lower())
                parts.append(s)
        folded = sum(int(m.get("rolled_up") or 1) for m in ms)
        people = sorted({p for m in ms for p in (m.get("people") or []) if isinstance(p, str)})[:12]
        tags = sorted({str(t) for m in ms for t in (m.get("tags") or []) if t not in ("highlights", "day_summary")})[:12]
        topics = sorted({str(t) for m in ms for t in (m.get("topics") or [])})[:8]
        out.append({"id": f"ltm_{tag}_{b}", "text": f"{label}: " + " ".join(parts) if parts else label,
                    "tick": max(int(m.get("tick") or 0) for m in ms), "importance": round(max(_imp(m) for m in ms), 2),
                    "tags": [tag] + tags, **({"people": people} if people else {}), **({"topics": topics} if topics else {}),
                    "rolled_up": folded})
    return out


def roll_up(c, now_tick):
    ltm = c.get("long_term_memory")
    if not isinstance(ltm, list) or len(ltm) <= KEEP_RECENT + KEEP_IMPORTANT + SLACK:
        return 0
    before = len(ltm)
    ltm = [m for m in ltm if isinstance(m, dict)]
    ltm.sort(key=lambda m: m.get("tick") or 0)
    recent, older = ltm[-KEEP_RECENT:], ltm[:-KEEP_RECENT]
    summaries = [m for m in older if (m.get("tags") or [None])[0] in ("day_summary", "week_summary")]
    plain = [m for m in older if m not in summaries]
    keep = sorted((m for m in plain if _keeper(m)), key=lambda m: -_imp(m))[:KEEP_IMPORTANT]
    keep_ids = {id(m) for m in keep}
    fold = [m for m in plain if id(m) not in keep_ids]
    # a day whose entries were partly rolled up before: its summary takes the rest in (one summary per day)
    all_days = _merge([m for m in summaries if m["tags"][0] == "day_summary"], _fold(fold, DAY, "day_summary", "That day"))
    # day summaries past WEEKS_AFTER_DAYS become week summaries
    cutoff = now_tick - WEEKS_AFTER_DAYS * DAY
    old_days = [m for m in all_days if (m.get("tick") or 0) < cutoff]
    weeks = [m for m in summaries if m["tags"][0] == "week_summary"]
    if old_days:
        weeks = _merge(weeks, _fold(old_days, WEEK, "week_summary", "That week"))
    young_days = [m for m in all_days if (m.get("tick") or 0) >= cutoff]
    out = sorted(weeks + young_days + keep, key=lambda m: m.get("tick") or 0) + recent
    c["long_term_memory"] = out
    return before - len(out)


def _merge(old, new):
    """A day or week rolled up again (more of it came in) replaces its earlier summary, keeping both texts short."""
    by_id = {m["id"]: m for m in old}
    for m in new:
        prev = by_id.get(m["id"])
        if prev:
            text = prev["text"] + " " + m["text"].split(": ", 1)[-1]
            m = {**m, "text": text if len(text) <= 900 else text[:900].rsplit(" ", 1)[0] + "...",
                 "rolled_up": int(prev.get("rolled_up") or 1) + int(m.get("rolled_up") or 1),
                 "importance": max(_imp(prev), _imp(m))}
        by_id[m["id"]] = m
    return list(by_id.values())


def _job(world, timer=None):
    now = int(world.get("tick", 0) or 0)
    for c in (world.get("characters") or {}).values():
        if isinstance(c, dict):
            try:
                n = roll_up(c, now)
                if n:
                    print(f"[memory_rollup] {c.get('name')}: {n} long-term memories rolled up "
                          f"({len(c['long_term_memory'])} left)")
            except Exception as exc:                      # noqa: BLE001
                print(f"[memory_rollup] {c.get('id')}: {exc!r}")


scheduler.register_recurring("memory_rollup", _job, 3600, 600)    # a length check most of the time
