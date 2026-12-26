"""
systems/agreements.py -- what people agreed to actually gets done (or noticed when it isn't), and each character keeps a
list of their agreements.

Live (2026-11-28): two characters negotiated a cleaning schedule, each found a compromise -- and nothing changed. The
agreement was recorded (social/contracts.py: 26 of them, "Household Chores Schedule: Daniel cleans the kitchen, Pamela
the living room", ...) but every term was check_type "manual": nothing turned it into something to do, nothing noticed it
being kept or broken, and the characters only heard about it in a conversation with that same person.

So every term of an agreement in force becomes one of:

    task    a chore or errand ("clean the kitchen", "do the dishes every day", "take out the trash") -> a real
            expectation for the person responsible (systems/expectations.py::synthesize_expectation -- on their to-do
            list, pressing as the day runs out; the id starts with the activity, so the things that help with it come to
            mind -- brain/intention_needs.py). Doing a matching activity keeps it (social/contracts.py::kept); a period
            that passes without it is a violation (the other side is told, a grievance as usual).
    once    a one-off ("make a cleaning schedule", "talk about it with the kids") -> on the to-do list until done; kept
            the next time they talk with the other party about it, or after doing a matching activity.
    rule    a way to behave ("knock before coming in", "let each other know", "no shouting") -> a standing reminder.

    c["agreements"] = [{"contract_id", "term_id", "title", "with": [ids], "mine": bool, "obligation", "kind",
                        "cadence", "activities", "expectation_id", "status", "kept", "missed", "last_kept_tick",
                        "since_tick"}]

in sync with the contracts in force (sweep: every SWEEP_EVERY sim seconds, and at once when one is made). Their own
prompt lists what they agreed to and what others agreed to do for them (section "agreements"); the inspector shows the
list.
"""

import re

from core import scheduler as _scheduler
from core.event_bus import subscribe as _subscribe

OWNER = "agreements"
SWEEP_EVERY = 600

# words in an obligation -> the activities that keep it (first match wins)
TASKS = [
    # personal ones asked of someone (systems/requests.py): "go wash your hands", "take a shower", "brush your teeth"
    (r"\bwash\w* (your |his |her |their |those |them )?hands|\bhand[- ]?wash", ["wash_hands", "use_hand_sanitizer"]),
    (r"\bshower|\bbath(e)?\b|wash (yourself|up properly)", ["take_shower", "take_bath"]),
    (r"\bbrush\w* (your |his |her |their )?teeth", ["brush_teeth"]),
    (r"\bdish(es)?\b|wash(ing)? up|dishwasher", ["wash_dishes", "load_dishwasher"]),
    # putting things away: before the meal words -- "put away his toys after dinner" was read as cooking (live
    # 2026-12-15), could never be kept, was missed every day; kept by picking up what's really lying around
    (r"\bput(ting)? (\w+ ){0,3}(away|back)\b|\bpick(ing)? up (the |his |her |their |your |my )?(toys?|things|stuff|clothes|"
     r"items|mess)|\btoys?\b|\bclutter", ["put_away_items"]),
    (r"\bclean(ing)?[ -]?up|\btid(y|ying) up|clean up after", ["dust_and_wipe", "clean", "wash_dishes", "vacuum"]),   # before "dinner"
    (r"\blaundry|wash(ing)? (the )?clothes|\bironing\b", ["do_laundry_fill", "do_laundry", "dry_laundry"]),
    (r"\btrash|garbage|rubbish|\bbins?\b|recycl", ["take_out_trash", "dispose_trash"]),
    # anything about cleaning or a mess, before the meal words: "dinner cleanup", "check on Christopher's mess after
    # dinner" were read as cooking (live 2026-12-03) -- no cleaning ever kept them, so they were missed every day and
    # every miss was another grievance and another argument about cleaning up after dinner
    (r"\bclean\w*|\btid(y|ying)\b|\bmess(y|es)?\b|\bdust\b|\bwipe\b", ["dust_and_wipe", "clean", "vacuum", "wash_dishes"]),
    (r"\bcook|dinner|\bmeals?\b|breakfast|lunch", ["cook_recipe", "cook", "prepare_food"]),
    (r"\bvacuum|hoover", ["vacuum"]),
    (r"\bplants?\b|\bgarden|\bweed|\byard|\blawn|outdoor", ["water_plants", "weed_plants"]),
    (r"\bhomework|study|studying", ["do_homework", "study"]),
    (r"\bshopping|groceries|grocery", ["buy_groceries", "go_shopping", "computer_order_item"]),
    (r"\bclean|tidy|tidying|\bmess\b|dust|wipe|kitchen|living room|bathroom|bedroom|\bspaces?\b|\brooms?\b|chores?",
     ["dust_and_wipe", "clean", "vacuum", "wash_dishes"]),
]
RULE = re.compile(r"\b(knock|ask (first|before)|call (first|before)|let (each other|me|them|him|her|us) know|tell "
                  r"(each other|me|them|an? \w+ \w*)|before leaving|announce|respect|boundar|don'?t|do not|never|stop|"
                  r"no more|quiet|keep (it )?down|be (more )?(nice|kind|polite|on time|understanding|patient|supportive|"
                  r"calm|honest|careful)|stay (focused|calm|on)|try (to|not)|patient|apologi[sz]e|listen|honest)\b", re.I)
ONCE = re.compile(r"\b(make|create|draw up|write|set up|come up with|figure out|agree on|plan|talk (to|with|about)|"
                  r"discuss|sit down)\b.*\b(schedule|plan|list|rota|routine|rules|system|chart|it|this|that)\b|"
                  r"\b(make|create) a (schedule|plan|list)\b", re.I)
DAILY = re.compile(r"\b(every ?day|daily|each day|every (morning|evening|night|day)|each (morning|evening|night)|"
                   r"after (dinner|meals|every meal)|after (themselves|ourselves|yourself|myself|himself|herself|self)|"
                   r"same time every|before bed|bedtime|at night)\b", re.I)
WEEKLY = re.compile(r"\b(every week|weekly|each week|weekends?|every (saturday|sunday|monday|tuesday|wednesday|"
                    r"thursday|friday)|(on )?(saturday|sunday|monday|tuesday|wednesday|thursday|friday)s|once a week|"
                    r"alternat\w*)\b", re.I)


# ── when: an agreement with a time in it goes on the schedule, as an expectation with that window ─────────────────────
# (the user, 2026-11-28: "anything that has been agreed upon that has a time component should be added to schedule ...
# as an expectation"). The window is when it's due; past its end without it, it's missed (systems/expectations.py).

_DAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
_DAY_RE = r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
# a time of day in words -> (start, end) -- first match wins, the more specific first
_PARTS = [
    (r"\bafter (dinner|supper|every meal|meals)\b", ("18:30", "20:30"), "after dinner"),
    (r"\bbefore (dinner|supper)\b", ("16:00", "18:00"), "before dinner"),
    (r"\bafter lunch\b", ("13:00", "14:30"), "after lunch"),
    (r"\bafter breakfast\b", ("08:00", "09:30"), "after breakfast"),
    (r"\bafter school\b", ("15:00", "17:00"), "after school"),
    (r"\bafter work\b", ("17:30", "19:30"), "after work"),
    (r"\b(before bed|bedtime|before (going to )?sleep)\b", ("20:00", "22:00"), "before bed"),
    (r"\b(every|each|in the|this|tomorrow) morning|\bmornings\b", ("07:00", "10:00"), "in the morning"),
    (r"\b(at )?(noon|midday|lunchtime)\b", ("11:30", "13:00"), "around noon"),
    (r"\b(every|each|in the|this|tomorrow) afternoon|\bafternoons\b", ("13:00", "17:00"), "in the afternoon"),
    (r"\b(every|each|in the|this|tomorrow) evening|\bevenings\b|\btonight\b", ("18:00", "21:00"), "in the evening"),
    (r"\b(at|every|each) night\b", ("20:00", "23:00"), "at night"),
]
_CLOCK = re.compile(r"\b(at|by|before|around|from)\s+(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.|o'?clock)?"
                    r"(?:\s*(?:-|to|until|till)\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?)?", re.I)


def _hhmm(h, m=0):
    return f"{int(h) % 24:02d}:{int(m):02d}"


def _to24(h, m, ampm, hint_pm):
    h, m = int(h), int(m or 0)
    ap = (ampm or "").lower().replace(".", "")
    if ap.startswith("p") and h < 12:
        h += 12
    elif ap.startswith("a") and h == 12:
        h = 0
    elif not ap and hint_pm and 1 <= h <= 7:     # "at 7" for a chore means the evening
        h += 12
    return h, m


def parse_time(obligation, term=None):
    """{"start", "end", "weekdays", "label"} when the agreement says when (a clock time, a part of the day, a day of the
    week -- in the words or the term's own deadline / frequency), else None."""
    text = " ".join(str(x or "") for x in (obligation, (term or {}).get("deadline"), (term or {}).get("frequency")))
    low = text.lower()
    weekdays, day_label = None, None
    if re.search(r"\bweekends?\b", low):
        weekdays, day_label = [5, 6], "weekends"
    elif re.search(r"\bweekdays\b|\bschool (days|nights)\b", low):
        weekdays, day_label = [0, 1, 2, 3, 4], "weekdays"
    else:
        found = re.findall(_DAY_RE + r"(s?)", low)
        if found:
            weekdays = sorted({_DAYS[d] for d, _ in found})
            day_label = " and ".join(d.capitalize() + pl for d, pl in dict.fromkeys(found))
    start = end = part_label = None
    m = _CLOCK.search(text)
    if m and (m.group(4) or m.group(5) or m.group(1).lower() in ("at", "by", "around")) \
            and not re.match(r"\d+\s*(minutes?|hours?|days?|times?|weeks?)", text[m.start(2):], re.I):
        h, mi = _to24(m.group(2), m.group(3), m.group(4), True)
        if h <= 23 and mi <= 59:
            word = m.group(1).lower()
            if m.group(5):
                eh, emi = _to24(m.group(5), m.group(6), m.group(7) or m.group(4), True)
                start, end = _hhmm(h, mi), _hhmm(eh, emi)
            elif word in ("by", "before"):           # a deadline: the couple of hours before it
                start, end = _hhmm(max(0, h - 2), mi), _hhmm(h, mi)
            else:
                start, end = _hhmm(h, mi), _hhmm(min(23, h + 1), mi) if h < 23 else "24:00"
            part_label = f"{word} {_hhmm(h, mi)}"
    if start is None:
        for pat, (a, b), label in _PARTS:
            if re.search(pat, low):
                start, end, part_label = a, b, label
                break
    if start is None and weekdays is None:
        return None
    return {"start": start or "00:00", "end": end or "24:00", "weekdays": weekdays,
            "label": ", ".join(x for x in (day_label, part_label) if x)}


# a single occasion, not a routine: "clean the living room tomorrow", "one day this week", "the next day". These were read
# as daily -- every "fine, I'll do it tomorrow" became a chore for every day from then on, missed (a broken agreement, a
# grievance, another argument, another agreement...) whenever a day went by without it.
ONE_OFF = re.compile(r"\b(tomorrow|today|tonight|the next day|next (week|time|weekend)|one day|some ?day|this "
                     r"(week|weekend|afternoon|evening|morning)|later|soon|as soon as|right away|asap|first thing|"
                     r"once)\b", re.I)
_ROOMS = ("living room", "kitchen", "bathroom", "bedroom", "dining room", "laundry", "garage", "corridor", "hallway",
          "yard", "garden", "toilet", "restroom")

ONCE_LAPSE_TICKS = 2 * 86400     # a one-off not done in two days is let go


def classify(obligation):
    """("task" | "once" | "rule", cadence, [activities]) for a term's words. A task with no activities ("check on
    Christopher before bed", "set aside time each week to talk") is kept by talking with the other party."""
    text = str(obligation or "")
    acts = next((a for pat, a in TASKS if re.search(pat, text, re.I)), [])
    daily, weekly = bool(DAILY.search(text)), bool(WEEKLY.search(text))
    if RULE.search(text) and not acts:
        return "rule", None, []
    if daily or weekly:
        return "task", ("daily" if daily else "weekly"), acts
    if acts and ONE_OFF.search(text):
        return "once", "once", acts        # done by doing it, once
    if ONCE.search(text):
        return "once", "once", []          # "make a schedule", "talk it over": done by talking it through
    # no "every day" / "each week" in it: a one-time thing (the user, 2026-12-15: "if an agreement doesn't say weekly or
    # daily then I assume it's a one time agreement") -- a chore used to default to daily
    return "once", "once", acts


def _cadence_for(kind, cadence, when):
    """A task on more than one day a week (or no day named) is daily; on one or two named days, weekly -- the window
    falls on those days either way."""
    if kind != "task" or not when or not when.get("weekdays"):
        return cadence
    return "weekly" if len(when["weekdays"]) == 1 else "daily"


def chore_key(obligation, acts):
    """What a chore term is about, for spotting the same chore agreed over and over in different words ("clean the
    living room", "clean living room", "handle the living room", "Living room"): the room it names, else the first
    activity that keeps it."""
    low = str(obligation or "").lower()
    room = next((r for r in _ROOMS if r in low), None)
    return room or (acts[0] if acts else _norm(obligation))


def _norm(text):
    return re.sub(r"[^a-z ]", "", str(text or "").lower()).strip()


def _expectation_id(term_acts, contract_id, term_id):
    stem = term_acts[0] if term_acts else "agreement"
    return f"{stem}_agreed_{str(contract_id)[-6:]}_{term_id}"


_RULE_STOP = {"a", "an", "the", "to", "of", "and", "or", "before", "each", "other", "other's", "s", "we", "you", "i",
              "our", "your", "their", "them", "always", "please", "will", "should", "be", "others"}


def same_rule(a, b):
    """Two wordings of the same rule: one inside the other, or most of their words shared."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na in nb or nb in na:
        return True
    wa = set(re.findall(r"[a-z']+", na)) - _RULE_STOP
    wb = set(re.findall(r"[a-z']+", nb)) - _RULE_STOP
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= 0.75


def _names(world, ids):
    chars = world.get("characters") or {}
    return [((chars.get(i) or {}).get("name") or i).split(" ")[0] for i in ids]


def _in_force(world):
    try:
        from social.contracts import IN_FORCE, normalize
    except Exception:                                     # noqa: BLE001
        IN_FORCE, normalize = ("active", "violated", "disputed", "renegotiating", "accepted"), (lambda k: k)
    for k in (world.get("social_contracts") or {}).values():
        if not isinstance(k, dict):
            continue
        normalize(k)
        if (k.get("state") or k.get("status")) in IN_FORCE:
            yield k


def sync(world):
    """Bring every character's agreement list (and the expectations behind their tasks) in line with the contracts in
    force: new terms added, ended ones dropped."""
    chars = world.get("characters") or {}
    want = {}                                             # (char id, contract id, term id) -> entry
    kmap = {}
    from social.contracts import is_nothing, terminate
    for k in _in_force(world):
        if k.get("terms") and all(is_nothing(t.get("obligation") or t.get("commitment")) for t in k["terms"]):
            terminate(world, k)                           # an agreement about nothing isn't one
            continue
        kmap[k.get("id")] = k
        parties = [p for p in k.get("parties") or [] if p in chars]
        for t in k.get("terms") or []:
            if t.get("dropped_tick"):                     # let go of (too many of one's own: _cap) -- for good
                continue
            who = t.get("responsible_party") or t.get("party")
            if who not in chars:
                continue
            ob = t.get("obligation") or t.get("commitment") or ""
            if is_nothing(ob):                            # "nothing": made before these were turned away
                continue
            kind, cadence, acts = classify(ob)
            when = parse_time(ob, t) if kind != "rule" else None
            for p in parties:
                mine = p == who
                # the same promise in two agreements (agreed again later): one entry, the newest agreement. A chore is
                # the same chore whoever else it was agreed with and however it was worded (live, 2026-12-01: 13-18
                # cleaning tasks per person, near-duplicates from one argument after another, each one missed and
                # reported as broken on its own)
                ck = chore_key(ob, acts) if kind in ("task", "once") and acts else None
                others = {o for o in parties if o != p}
                dup = next((key for key, v in want.items() if key[0] == p and (
                            (v["responsible"] == who and (
                                (ck is not None and v.get("_chore") == ck and v["kind"] in ("task", "once")) or
                                (_norm(v["obligation"]) == _norm(ob) and set(v["with"]) == others))) or
                            # a rule is one rule however many of them it binds, and agreed again in other words it's
                            # still that rule (live 2026-12-15, Margaret: "knock or call before entering" twice -- once
                            # for her, once for Rachel -- and again from an older agreement, "...each other's homes")
                            (kind == "rule" and v["kind"] == "rule" and set(v["with"]) == others
                             and same_rule(v["obligation"], ob)))), None)
                mutual = False
                if dup:
                    mutual = want[dup].get("mutual") or want[dup]["responsible"] != who
                    if (k.get("created_tick") or 0) < (want[dup].get("_created") or 0):
                        want[dup]["mutual"] = mutual
                        continue
                    want.pop(dup)
                want[(p, k["id"], t.get("id"))] = {"_created": k.get("created_tick") or 0, "_chore": ck,
                    "mutual": mutual, "importance": t.get("importance"), "asked_by": t.get("asked_by"),
                    "lapse_s": t.get("lapse_s"), "false_comply": t.get("false_comply_by") == p,
                    "contract_id": k["id"], "term_id": t.get("id"), "title": k.get("title") or "an agreement",
                    "with": [o for o in parties if o != p], "responsible": who, "mine": mine, "obligation": ob[:120],
                    "kind": kind, "cadence": _cadence_for(kind, cadence, when), "activities": acts, "time": when,
                    # a "yes" not meant (systems/requests.py): no task for them -- they never mean to do it
                    "expectation_id": _expectation_id(acts, k["id"], t.get("id"))
                    if mine and kind != "rule" and t.get("false_comply_by") != p else None,
                }
    _record(world, want)
    for holder, a in _cap(world, want):
        keeping = [v for key, v in want.items() if key[0] == holder and v["mine"] and v["kind"] == "task"
                   and v["cadence"] == a["cadence"]]
        _let_go(world, holder, a, keeping, kmap.get(a["contract_id"]))
    from systems.expectations import synthesize_expectation
    for cid, c in chars.items():
        have = {(a["contract_id"], a["term_id"]): a for a in c.get("agreements") or []}
        mine_now = {key[1:]: v for key, v in want.items() if key[0] == cid}
        out = []
        for key, spec in mine_now.items():
            spec = {k2: v for k2, v in spec.items() if k2 not in ("_created", "_chore", "_kept", "_missed")}
            a = have.get(key)
            if a is None:
                a = dict(spec, status="pending", kept=0, missed=0, last_kept_tick=None, since_tick=world.get("tick", 0),
                         _missed_seen=0)
            else:
                old_eid = a.get("expectation_id")
                a.update({k: v for k, v in spec.items() if k not in ("status",)})
                if old_eid and old_eid != a.get("expectation_id"):          # read differently now: the old task goes
                    (c.get("expectations") or {}).pop(old_eid, None)
                    try:
                        from brain.intentions import remove_intention
                        remove_intention(c, f"expectation:{old_eid}")
                    except Exception:                     # noqa: BLE001
                        pass
            eid = a.get("expectation_id")
            if a.get("kind") == "once" and a.get("status") not in ("done", "lapsed") \
                    and world.get("tick", 0) - (a.get("since_tick") or 0) > (a.get("lapse_s") or ONCE_LAPSE_TICKS):
                a["status"] = "lapsed"                    # a one-off left undone for days: let go
                if a.get("mine") and a.get("asked_by"):   # something asked of them: the asker notices it wasn't done
                    try:
                        from systems.requests import on_lapsed
                        on_lapsed(world, c, a)
                    except Exception as exc:              # noqa: BLE001
                        print(f"[agreements] request lapsed: {exc!r}")
            if a.get("status") == "lapsed" and eid:
                (c.get("expectations") or {}).pop(eid, None)
                try:
                    from brain.intentions import remove_intention
                    remove_intention(c, f"expectation:{eid}")
                except Exception:                         # noqa: BLE001
                    pass
            elif eid and eid not in (c.get("expectations") or {}) and a.get("status") != "done":
                e = synthesize_expectation(c, eid, a["cadence"] or "once", "chores", True,
                                           blame_ids=[], grievance_event_type="contract_violated")
                e["agreement"] = {"contract_id": a["contract_id"], "term_id": a["term_id"]}
            if eid and (c.get("expectations") or {}).get(eid) is not None:
                c["expectations"][eid]["owed_to"] = [o for o in a.get("with") or [] if o != c.get("id")]
            e = (c.get("expectations") or {}).get(eid) if eid else None
            if e is not None:                             # on the schedule at the agreed time (time_window)
                when = a.get("time")
                at = when["label"] if when and when.get("label") and when["label"].lower() not in a["obligation"].lower() else ""
                e["label"] = f"{a['obligation']} ({at + ', ' if at else ''}agreed with {', '.join(_names(world, a['with'])) or 'them'})"
                tw = {k2: when[k2] for k2 in ("start", "end", "weekdays")} if when else None
                if e.get("time_window") != tw or e.get("cadence") != (a["cadence"] or "once"):
                    e["time_window"] = tw
                    e["cadence"] = a["cadence"] or "once"
                    e["current_period_key"] = None        # the window is worked out again on the next update
                    e["window_start_tick"] = e["window_end_tick"] = None
            out.append(a)
        for key, a in have.items():                       # ended / renegotiated away: its expectation goes too
            if key not in mine_now and a.get("expectation_id"):
                (c.get("expectations") or {}).pop(a["expectation_id"], None)
                try:
                    from brain.intentions import remove_intention
                    remove_intention(c, f"expectation:{a['expectation_id']}")
                except Exception:                         # noqa: BLE001
                    pass
        if out or c.get("agreements"):
            c["agreements"] = out


# At most this many standing chores of one's own (the user, 2026-12-15: "limit daily and weekly agreements to just 5
# daily ones and weekly to 10 ... like with the issues, and drop the less important"): past it, the least important go
# (priority below) -- for the other party too.
MAX_OWN = {"daily": 5, "weekly": 10}
_WEIGHT = [  # what it's for (its activities) -> how much it matters
    (("cook_recipe", "cook", "prepare_food", "wash_dishes", "load_dishwasher", "do_laundry_fill", "do_laundry",
      "take_out_trash", "dispose_trash", "do_homework", "study", "feed_child", "buy_groceries"), 3.0),
    (("dust_and_wipe", "clean", "vacuum"), 2.0),
    (("water_plants", "weed_plants"), 1.0),
]


def _record(world, want):
    """How each agreement has gone so far (kept / missed, from the holder's current list) -- for priority()."""
    chars = world.get("characters") or {}
    for key, v in want.items():
        a = next((x for x in (chars.get(key[0]) or {}).get("agreements") or []
                  if (x.get("contract_id"), x.get("term_id")) == key[1:]), None)
        if a:
            v["_kept"], v["_missed"] = a.get("kept", 0), a.get("missed", 0)


def priority(world, v, holder_id, now):
    """How much one of holder's own standing agreements matters: what it's for, who it's with, how it's going, how new."""
    acts = set(v.get("activities") or [])
    p = next((w for keys, w in _WEIGHT if acts & set(keys)), 1.5)
    chars = world.get("characters") or {}
    me = chars.get(holder_id) or {}
    for o in v.get("with") or []:
        rel = (me.get("relationships") or {}).get(o) or {}
        labels = set(rel.get("labels") or [])
        other = chars.get(o) or {}
        try:
            from systems.family_roles import in_charge_of
            boss = in_charge_of(world, other, me)
        except Exception:                                 # noqa: BLE001
            boss = False
        if boss or labels & {"partner", "spouse", "girlfriend", "boyfriend", "husband", "wife"}:
            p += 2.0
            break
        if other.get("household_id") and other.get("household_id") == me.get("household_id"):
            p += 1.0
            break
    # how much it matters to whoever asked for it, as they put it when it was agreed (1-5; 3 when not said)
    p += 1.5 * ((v.get("importance") or 3) - 3)
    kept, missed = v.get("_kept", 0), v.get("_missed", 0)
    p += min(1.0, 0.2 * kept) - min(1.0, 0.15 * missed)
    if now - (v.get("_created") or 0) < 2 * 86400:
        p += 0.5
    return p


def _cap(world, want):
    """Drop the least important of anyone's own daily / weekly chores past MAX_OWN. Returns what was dropped:
    [(holder id, the agreement)]."""
    now = world.get("tick", 0)
    gone = set()
    dropped = []
    for cadence, n in MAX_OWN.items():
        per = {}
        for key, v in want.items():
            if v["mine"] and v["kind"] == "task" and v["cadence"] == cadence:
                per.setdefault(key[0], []).append(key)
        for holder, keys in per.items():
            keys.sort(key=lambda k: (priority(world, want[k], holder, now), want[k].get("_created") or 0), reverse=True)
            for k in keys[n:]:
                gone.add(k[1:])
                dropped.append((holder, want[k]))
    for k in [k for k in want if k[1:] in gone]:          # gone for the other party too
        want.pop(k, None)
    return dropped


def _let_go(world, holder_id, a, keeping=(), contract=None):
    """One of their own chores dropped (too many): for good (the term is marked), and they're to tell the other party
    -- the user, 2026-12-15: "but they also need to inform the party in question" -- which ones they're keeping
    instead: "tell them what agreements take precedence, in case the other party would like to try and get them out of a
    current agreement to reinstate their own". Told the next time they speak (on_speech: _tell_drop)."""
    k = contract or _contract(world, a["contract_id"])
    t = next((t for t in (k or {}).get("terms") or [] if t.get("id") == a["term_id"]), None)
    if t is not None:
        t["dropped_tick"] = world.get("tick", 0)
    c = (world.get("characters") or {}).get(holder_id)
    if not c:
        return
    names = ", ".join(_names(world, a.get("with") or [])) or "them"
    kept = [f"{v['obligation']} (with {', '.join(_names(world, v.get('with') or [])) or 'them'})" for v in keeping][:5]
    why = (f"you've taken on too much -- you can't keep up \"{a['obligation']}\" any more"
           + (f"; what comes first: {'; '.join(kept)}" if kept else ""))
    notes = c.setdefault("_drop_notices", {})
    for o in a.get("with") or []:
        notes.setdefault(o, []).append({"obligation": a["obligation"], "cadence": a.get("cadence"), "kept": kept,
                                        "tick": world.get("tick", 0), "contract_id": a["contract_id"],
                                        "term_id": a["term_id"]})
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
        f"You're letting go of \"{a['obligation']}\" (agreed with {names}): {why}. Tell {names} so they know.")
    try:
        from systems.conversation_motivation import raise_intention
        for o in a.get("with") or []:
            raise_intention(c, world, "exchange_information", o, 0.7,
                            f"tell them you won't be doing \"{a['obligation']}\" any more -- {why}",
                            subject=f"dropping {a['obligation']}")
        from brain.memory import store_memory
        store_memory(c, f"I'm giving up \"{a['obligation']}\" (agreed with {names}) -- too much on my plate.",
                     importance=0.35, tags=["agreement", "dropped"], tick=world.get("tick", 0), source="internal",
                     people=list(a.get("with") or []))
    except Exception as exc:                              # noqa: BLE001
        print(f"[agreements] let go: {exc!r}")


def _contract(world, kid):
    return (world.get("social_contracts") or {}).get(kid)


def _keep(world, c, a, how):
    """c kept term a: the expectation met, the contract told, the record updated."""
    tick = world.get("tick", 0)
    if a.get("expectation_id"):
        try:
            from systems.expectations import satisfy_expectation
            satisfy_expectation(c, a["expectation_id"], world)
        except Exception as exc:                          # noqa: BLE001
            print(f"[agreements] satisfy: {exc!r}")
    k = _contract(world, a["contract_id"])
    if k:
        try:
            from social.contracts import kept
            kept(world, k, c["id"], a["term_id"])
        except Exception as exc:                          # noqa: BLE001
            print(f"[agreements] kept: {exc!r}")
    a["kept"] = a.get("kept", 0) + 1
    a["last_kept_tick"] = tick
    a["_kept_key"] = _period_key(world, a)
    a["status"] = "done" if a.get("kind") == "once" else "kept"
    a["how"] = how
    for o in (world.get("characters") or {}).values():   # the other side's copy of the same term
        for b in o.get("agreements") or []:
            if b is not a and b.get("contract_id") == a["contract_id"] and b.get("term_id") == a["term_id"]:
                b.update(status=a["status"], kept=a["kept"], last_kept_tick=tick, how=how)


def on_activity_finished(data, world):
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    t = (data or {}).get("activity_type")
    if not c or not t:
        return
    for a in c.get("agreements") or []:
        if a.get("mine") and a.get("kind") in ("task", "once") and t in (a.get("activities") or []):
            if a.get("kind") == "task" and a.get("_kept_key") == _period_key(world, a):
                continue                                  # already kept this period
            _keep(world, c, a, f"did {t.replace('_', ' ')}")


DROP_NOTICE_KEPT_S = 4 * 86400


def _tell_drop(world, c, target_id):
    """c speaks to target: any chore c let go of that was agreed with target is told now -- with what c keeps doing
    instead, so target can try to talk c into dropping one of those for theirs (a "persuade" intention)."""
    notes = (c.get("_drop_notices") or {}).pop(target_id, None)
    if not notes:
        return
    o = (world.get("characters") or {}).get(target_id)
    tick = world.get("tick", 0)
    if not o:
        return
    who = (c.get("name") or "they").split(" ")[0]
    for n in notes:
        if tick - n["tick"] > DROP_NOTICE_KEPT_S:
            continue
        first = "; ".join(n.get("kept") or []) or "other things"
        o.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"{who} told you they won't keep doing \"{n['obligation']}\" any more -- too much on their plate. What "
            f"they're keeping instead: {first}. If yours matters more, you could try to talk them into giving up one "
            f"of those and keeping yours.")
        try:
            from brain.memory import store_memory
            store_memory(o, f"{c.get('name')} gave up \"{n['obligation']}\" that we'd agreed -- they're keeping {first} "
                            f"instead.", importance=0.4, tags=["agreement", "dropped"], tick=tick, source="heard",
                         people=[c["id"]])
            from systems.conversation_motivation import raise_intention
            raise_intention(o, world, "persuade", c["id"], 0.55,
                            f"get {who} to keep \"{n['obligation']}\" after all, in place of one of: {first}",
                            subject=f"keeping {n['obligation']}")
        except Exception as exc:                          # noqa: BLE001
            print(f"[agreements] tell drop: {exc!r}")


def on_speech(data, world):
    """A one-off like "make a schedule" / "talk about it" is done once they talk with the other party again; a chore
    they let go of is told (_tell_drop)."""
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    target = (data or {}).get("target_id")
    if not c or not target:
        return
    if (c.get("_drop_notices") or {}).get(target):
        _tell_drop(world, c, target)
    tick = world.get("tick", 0)
    for a in c.get("agreements") or []:
        if not (a.get("mine") and not a.get("activities") and target in (a.get("with") or [])):
            continue
        if a.get("kind") == "once" and a.get("status") not in ("done", "lapsed") and tick - (a.get("since_tick") or tick) >= 600:
            _keep(world, c, a, "talked it through")
        elif a.get("kind") == "task" and a.get("_kept_key") != _period_key(world, a):
            _keep(world, c, a, "talked with them")


def _period_key(world, a):
    cal = world.get("calendar") or {}
    if a.get("cadence") == "daily":
        return [cal.get("year"), cal.get("month"), cal.get("day")]
    if a.get("cadence") == "weekly":
        return [cal.get("year"), cal.get("week") or (int(cal.get("day") or 0) // 7)]
    return None


def check_missed(world):
    """A task's period that went by without it (systems/expectations.py counts missed_count): the agreement is broken
    -- reported once per miss (social/contracts.py::violation: the other side is told, a grievance as usual)."""
    for c in (world.get("characters") or {}).values():
        for a in c.get("agreements") or []:
            eid = a.get("expectation_id")
            if not (a.get("mine") and eid and a.get("kind") == "task"):
                continue
            e = (c.get("expectations") or {}).get(eid) or {}
            missed = int(e.get("missed_count") or 0)
            if missed > (a.get("_missed_seen") or 0):
                a["_missed_seen"] = missed
                a["missed"] = missed
                a["status"] = "missed"
                k = _contract(world, a["contract_id"])
                if k:
                    try:
                        from social.contracts import violation
                        violation(world, k, c["id"], a["obligation"], evidence=f"didn't {a['obligation']}")
                    except Exception as exc:              # noqa: BLE001
                        print(f"[agreements] violation: {exc!r}")
            elif e.get("status") == "pending" and a.get("status") == "kept" and not _kept_recently(world, a):
                a["status"] = "pending"                   # a new day / week: due again


def _kept_recently(world, a):
    return a.get("last_kept_tick") is not None and world.get("tick", 0) - a["last_kept_tick"] < (
        86400 if a.get("cadence") == "daily" else 7 * 86400)


_CLEANING_ACTS = {"dust_and_wipe", "clean", "vacuum", "clean_floors"}
ALREADY_CLEAN_AT = 80.0


def _already_clean(world, c, a):
    """A cleaning chore whose room is clean anyway (just cleaned by somebody, or never got dirty): nothing to do."""
    ob = (a.get("obligation") or "").lower()
    if not set(a.get("activities") or []) & _CLEANING_ACTS or "dish" in ob or "laundry" in ob:
        return False
    household = (world.get("households") or {}).get(c.get("household_id")) or {}
    home = household.get("home_id")
    if not home:
        return False
    from systems.chores import home_zones, get_room_cleanliness, recently_cleaned
    zones = home_zones(world, home)
    room = next((r for r in _ROOMS if r in (a.get("obligation") or "").lower()), None)
    if room:
        named = {z for z in zones if room.replace(" ", "_") in str(z).lower()}
        zones = named or zones
    return bool(zones) and all(recently_cleaned(world, z) or get_room_cleanliness(world, z) >= ALREADY_CLEAN_AT
                               for z in zones)


def things_lying_around(world, c):
    """Things put down in their home and left there (world["placed_items"]) that belong to someone in the household --
    what "put away the toys" can actually mean. Doors, fixtures and litter aren't things to put away."""
    household = (world.get("households") or {}).get(c.get("household_id")) or {}
    homes = set(household.get("building_ids") or []) | {household.get("home_id")}
    members = set(household.get("members") or []) | {c.get("id")}
    out = []
    for it in (world.get("placed_items") or {}).values():
        if not isinstance(it, dict) or it.get("fixture") or it.get("kept_here") or it.get("building_id") not in homes:
            continue
        ot = str(it.get("object_type") or "")
        from systems.litter import AWAY_KINDS
        if ot.startswith("door") or (ot.startswith("litter") and it.get("litter") not in AWAY_KINDS):
            continue                                      # (a toy / book / board game left out is to be put away)
        if (it.get("owner_id") or it.get("placed_by") or it.get("left_by")) in members:
            out.append(it)
    return out


def _put_away_task(a):
    return "put_away_items" in (a.get("activities") or []) or "put_away_items" in classify(a.get("obligation"))[2]


def excuse_clean_rooms(world):
    """A cleaning task due today whose room is already clean counts as done for today -- no one has to clean a clean
    room just because they agreed to clean it daily, and not doing it isn't a broken promise (the user, 2026-12-01:
    "once cleaned it shouldn't need to be cleaned again right away")."""
    for c in (world.get("characters") or {}).values():
        for a in c.get("agreements") or []:
            if not (a.get("mine") and a.get("kind") in ("task", "once") and a.get("expectation_id")):
                continue
            if a.get("status") in ("done", "lapsed"):
                continue
            if a.get("kind") == "task" and a.get("_kept_key") == _period_key(world, a):
                continue
            nothing = _put_away_task(a) and not things_lying_around(world, c)
            if not nothing and not _already_clean(world, c, a):
                continue
            try:
                from systems.expectations import satisfy_expectation
                satisfy_expectation(c, a["expectation_id"], world)
            except Exception as exc:                      # noqa: BLE001
                print(f"[agreements] excuse: {exc!r}")
            a["_kept_key"] = _period_key(world, a)
            a["status"] = "done" if a.get("kind") == "once" else "kept"
            a["how"] = "there was nothing lying around to put away" if nothing else "it was already clean"


def remap_activities(world):
    """An agreement read with an older word list keeps what it means now: "put away his toys after dinner" was cooking
    until 2026-12-15, so it could never be kept and was missed every day."""
    for c in (world.get("characters") or {}).values():
        for a in c.get("agreements") or []:
            acts = classify(a.get("obligation"))[2]
            if "put_away_items" in acts and a.get("activities") != acts:
                a["activities"] = acts


def sweep(world, entry=None):
    try:
        remap_activities(world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[agreements] remap: {exc!r}")
    try:
        sync(world)
        excuse_clean_rooms(world)
        check_missed(world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[agreements] sweep: {exc!r}")


def on_contract_created(data, world):
    sweep(world)


# ── what they're told / what the inspector shows ─────────────────────────────────────────────────────────────────────

_STATUS = {"pending": "not done yet", "kept": "done", "done": "done", "missed": "missed last time", "lapsed": "let go"}


def prompt_lines(c, world):
    mine, theirs, rules = [], [], []
    for a in c.get("agreements") or []:
        who = ", ".join(_names(world, a.get("with") or [])) or "them"
        if a.get("status") == "lapsed":
            continue
        if a.get("kind") == "rule":
            rules.append(f"{a['obligation']} (with {who}{', both of you' if a.get('mutual') else ''})")
        elif a.get("mine"):
            when = {"daily": " every day", "weekly": " every week"}.get(a.get("cadence"), "")
            if (DAILY if a.get("cadence") == "daily" else WEEKLY).search(a["obligation"]):
                when = ""                                 # it says so already ("... every day every day")
            if (a.get("time") or {}).get("label") and a["time"]["label"].lower() not in a["obligation"].lower():
                when += f" ({a['time']['label']})"
            matters = ""
            if (a.get("importance") or 0) >= 4 and a.get("asked_by"):
                matters = f"; it matters a lot to {', '.join(_names(world, [a['asked_by']]))}"
            mine.append(f"{a['obligation']}{when} -- agreed with {who}; {_STATUS.get(a.get('status'), a.get('status'))}{matters}")
        else:
            from systems.family_roles import is_child, in_charge_of, household_matter
            boss = (world.get("characters") or {}).get(a.get("responsible"))
            if is_child(c) and in_charge_of(world, boss, c) and household_matter("contract_violated",
                                                                                   {"obligation": a.get("obligation")}):
                continue                                  # the grown-ups' chores aren't a child's to keep track of
            by = ", ".join(_names(world, [a.get("responsible")]))
            theirs.append(f"{by}: {a['obligation']} ({_STATUS.get(a.get('status'), a.get('status'))})")
    out = []
    if mine:
        out.append("What you agreed to do: " + "; ".join(mine[:4]) + ".")
    if theirs:
        out.append("What others agreed to do: " + "; ".join(theirs[:4]) + ".")
    if rules:
        out.append("What you agreed on: " + "; ".join(rules[:3]) + ".")
    return out


_scheduler.register_recurring(OWNER, sweep, SWEEP_EVERY, offset=300)
_subscribe("activity_finished", on_activity_finished)
_subscribe("speech_spoken", on_speech)
_subscribe("social_contract_created", on_contract_created)
