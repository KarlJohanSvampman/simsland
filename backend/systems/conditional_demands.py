"""
systems/conditional_demands.py -- ultimatums (the user, 2026-12-17).

One character (the source) puts a condition on another (the subject): do this, this many times, (by then) -- or lose
something. Nobody has to agree to it: it's in effect as soon as the subject has been told (in person, on the phone, by
text), and not before.

  demand   world["conditional_demands"][id] = {
             "id", "source_id", "subject_id", "text",
             "condition": {"kind", "text", "activities", "target_id", "about", "expectation"},
             "times", "done", "expires_tick" (or None: it stands until met, withdrawn or enforced),
             "stakes": [{"kind", "text", "item_id" | "prop_id" | "contract_id" | "contract_type", "for_s"}],
             "state": "unannounced" | "active" | "met" | "failed" | "withdrawn",
             "response": None | "comply" | "defy", "created_tick", "informed_tick", "ended_tick", "log"}

  condition kinds
    activity      a chore or activity ("clean your room", "do the dishes", "go to the gym"): a matching activity done
                  (the agreements' task words, systems/agreements.py::TASKS, then the activity names themselves)
    work          go to work: a day they went to work
    expectation   show up to family dinner, get the kids to school: that expectation met (systems/expectations.py)
    sorry         say you're sorry (to the source, or to whoever's named)
    forgiveness   ask someone's forgiveness
    talk          talk to X about Y: words about Y said to X
    confront      confront X about Y: the same, said to X
    leisure       go out to something ("go to the game with us"): a trip out for it
    stop          stop doing X: doing it at all breaks the demand at once

  stakes (what the source takes away, or puts in place, if it isn't met)
    item          something of the source's they have (on loan, or given conditionally) -- or, from a parent to a minor,
                  anything of the child's -- taken back
    prop          the use of something at home (the TV, the computer, the console, the car) -- banned for a while
    contract_end  an agreement between them that the source ends ("the deal's off")
    grounding / curfew   an authority contract on a child (systems/social_contracts.py)
    contract      a new rule they'll be held to ("you'll do the dishes every day")
    other         anything else ("I'm moving out") -- the source is told it's time to follow through

  the subject's answer  respond_to_ultimatum: "comply" puts it on their own to-do list as a matching expectation
                        (pressing as the deadline nears, kept by doing it); "defy" says they won't. Neither is needed
                        for it to count -- only whether they do it.

Actions: issue_ultimatum (person; "condition; times; by when; or else"), respond_to_ultimatum, withdraw_ultimatum,
enforce_ultimatum (one with no deadline, called as failed).
"""

import re
import uuid
from datetime import date, timedelta

OWNER = "conditional_demands"
SWEEP_EVERY = 60
EARSHOT = 7.0                     # tiles: told in person on the spot
DEFAULT_BAN_S = 7 * 86400
MAX_ACTIVE_PER_SOURCE = 4
_WORDNUM = {"once": 1, "one": 1, "twice": 2, "two": 2, "three": 3, "thrice": 3, "four": 4, "five": 5, "six": 6,
            "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_STOP = {"a", "an", "the", "your", "my", "his", "her", "their", "our", "to", "of", "and", "or", "about", "with", "for",
         "it", "that", "this", "me", "him", "them", "you", "up", "on", "in", "at", "be", "go", "get", "do", "some"}
_DEVICE_WORDS = {"tv": ["tv", "television"], "television": ["tv", "television"], "computer": ["computer", "pc", "laptop", "desk"],
                 "pc": ["computer", "pc"], "laptop": ["laptop", "computer"], "console": ["console", "playstation", "xbox", "game"],
                 "playstation": ["console", "playstation"], "xbox": ["console", "xbox"], "games": ["console", "game", "computer"],
                 "video games": ["console", "game"], "gaming": ["console", "game", "computer"], "car": ["car"],
                 "piano": ["piano"], "guitar": ["guitar"], "stereo": ["stereo", "speaker"], "internet": ["router", "computer"]}


def store(world):
    return world.setdefault("conditional_demands", {})


def _chars(world):
    return world.get("characters") or {}


def _first(c):
    return str((c or {}).get("name") or "someone").split(" ")[0]


def _pron(c):
    return "she" if (c or {}).get("sex") == "female" else "he"


def _obj(c):
    return "her" if (c or {}).get("sex") == "female" else "him"


def _words(text):
    return [w for w in re.findall(r"[a-z']+", str(text or "").lower()) if w not in _STOP and len(w) > 2]


def _person_named(world, text, exclude=()):
    low = str(text or "").lower()
    for c in _chars(world).values():
        if c.get("id") in exclude:
            continue
        for n in (c.get("first_name"), str(c.get("name") or "").split(" ")[0], c.get("name")):
            if n and re.search(rf"\b{re.escape(str(n).lower())}\b", low):
                return c
    return None


# ── reading what was said ────────────────────────────────────────────────────────────────────────────────────────

def parse_times(text):
    t = str(text or "").lower()
    m = re.search(r"\b(\d+)\s*(times|x\b|days?|nights?|evenings?|mornings?)", t)
    if m:
        return max(1, min(30, int(m.group(1))))
    for w, n in _WORDNUM.items():
        if re.search(rf"\b{w}\b(\s+(times|days?|nights?))?", t) and (w in ("once", "twice", "thrice") or
                                                                    re.search(rf"\b{w}\s+(times|days?|nights?)", t)):
            return n
    if re.search(r"\bevery (day|night|evening|morning)\b|\bdaily\b", t):
        return None                                       # every day: as many as the days until the deadline
    return 1


def parse_deadline(text, world):
    """The tick it expires at, or None."""
    t = str(text or "").lower()
    cal = world.get("calendar") or {}
    tick = world.get("tick", 0)
    now_min = cal.get("minute_of_day") or (cal.get("hour", 0) * 60 + cal.get("minute", 0))
    end_of_today = tick + (24 * 60 - now_min) * 60 - 1
    m = re.search(r"\b(?:in|within)\s+(\d+|a|an|one|two|three|four|five|six|seven)\s+(hours?|days?|weeks?)", t)
    if m:
        n = m.group(1)
        n = int(n) if n.isdigit() else _WORDNUM.get(n, 1)
        unit = {"h": 3600, "d": 86400, "w": 7 * 86400}[m.group(2)[0]]
        return tick + n * unit
    if re.search(r"\btonight\b|\bby the end of (the )?day\b|\btoday\b", t):
        return end_of_today
    if re.search(r"\btomorrow\b", t):
        return end_of_today + 86400
    m = re.search(r"\b(?:by|before|on|this|until)\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", t)
    if m:
        today = _WEEKDAYS.index(str(cal.get("weekday") or "monday").lower()) if str(cal.get("weekday") or "").lower() in _WEEKDAYS else 0
        ahead = (_WEEKDAYS.index(m.group(1)) - today) % 7 or 7
        return end_of_today + ahead * 86400
    if re.search(r"\b(this|the end of the) week\b|\bby the weekend\b", t):
        today = _WEEKDAYS.index(str(cal.get("weekday") or "monday").lower()) if str(cal.get("weekday") or "").lower() in _WEEKDAYS else 0
        return end_of_today + (6 - today) * 86400
    if re.search(r"\bnext week\b|\bfor a week\b|\bthis coming week\b", t):
        return tick + 7 * 86400
    m = re.search(r"\bby\s+(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?\b", t)
    if m:
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if ap == "pm" and h < 12:
            h += 12
        target = h * 60 + mi
        delta = (target - now_min) % (24 * 60) or 24 * 60
        return tick + delta * 60
    return None


def parse_condition(text, world, source, subject):
    """{"kind", "text", "activities", "target_id", "about", "expectation"}"""
    t = str(text or "").strip()
    low = t.lower()
    cond = {"kind": "activity", "text": t, "activities": [], "target_id": None, "about": [], "expectation": None}
    other = _person_named(world, t, exclude={subject.get("id")})
    if re.search(r"\b(stop|quit|no more|don't|do not|never)\b", low) and not re.search(r"\bsorry\b", low):
        cond["kind"] = "stop"
        cond["activities"] = _activities_for(low, world, loose=True)
        return cond
    if re.search(r"\bforgiv", low):
        cond.update(kind="forgiveness", target_id=(other or source)["id"])
        return cond
    if re.search(r"\b(sorry|apolog)", low):
        cond.update(kind="sorry", target_id=(other or source)["id"])
        return cond
    if re.search(r"\bconfront", low):
        cond.update(kind="confront", target_id=(other or source)["id"], about=_about(low))
        return cond
    if re.search(r"\b(talk|speak|have a word|sort (it|things) out|tell)\b", low) and (other or re.search(r"\babout\b", low)):
        cond.update(kind="talk", target_id=(other or source)["id"], about=_about(low))
        return cond
    if re.search(r"\b(go(ing)? to work|show up (for|at|to) work|your (job|shifts?)|work every|to work\b)", low):
        cond["kind"] = "work"
        return cond
    if re.search(r"\b(family )?dinner\b|\beat (with|together)|\bmeals? together", low) and re.search(
            r"\b(show up|be there|come|join|family|together|with us)\b", low):
        cond.update(kind="expectation", expectation="family_dinner_together")
        return cond
    if re.search(r"\b(kids|children) to school|\bschool run", low):
        cond.update(kind="expectation", expectation="get_kids_to_school")
        return cond
    acts = _activities_for(low, world)
    if acts:
        cond["activities"] = acts
        return cond
    if re.search(r"\b(go|come|join|show up)\b", low):
        cond.update(kind="leisure", about=_about(low))
        return cond
    cond["activities"] = _activities_for(low, world, loose=True)
    return cond


def _about(low):
    m = re.search(r"\babout\s+(.+)$", low)
    return _words(m.group(1) if m else low)[:5]


def _activities_for(low, world, loose=False):
    try:
        from systems.agreements import TASKS
        for pat, acts in TASKS:
            if re.search(pat, low, re.I):
                return list(acts)
    except Exception:                                     # noqa: BLE001
        pass
    if not loose:
        return []
    try:
        from systems.activities import ACTIVITIES
        names = list(ACTIVITIES)
    except Exception:                                     # noqa: BLE001
        names = []
    ws = set(_words(low))
    stems = {w[:5] for w in ws}
    out = [n for n in names if set(n.split("_")) & ws or {p[:5] for p in n.split("_")} & stems]
    return out[:8]


def _find_item(world, source, subject, words):
    """What of the source's does the subject have (or, a parent from a child: anything of theirs) that the words name?"""
    ws = set(_words(words))
    if not ws:
        return None
    authority = _is_authority(world, source, subject)
    pools = list(subject.get("inventory") or []) + list(subject.get("closet") or []) + \
        [i for i in (subject.get("worn") or {}).values() if i]
    best = None
    for it in pools:
        if not isinstance(it, dict):
            continue
        mine = it.get("owner_id") == source.get("id") or (it.get("loan") or {}).get("owner_id") == source.get("id")
        if not (mine or authority):
            continue
        name = set(_words(f"{it.get('name', '')} {str(it.get('template_id') or '').replace('_', ' ')} {it.get('category', '')}"))
        score = len(name & ws) * 2 + (1 if mine else 0)
        if name & ws and (best is None or score > best[0]):
            best = (score, it)
    return best[1] if best else None


def _find_prop(world, source, subject, words):
    low = str(words or "").lower()
    want = []
    for k, v in _DEVICE_WORDS.items():
        if re.search(rf"\b{re.escape(k)}\b", low):
            want += v
    if not want:
        return None
    hh = (world.get("households") or {}).get(subject.get("household_id")) or {}
    homes = set(hh.get("building_ids") or []) | ({hh.get("home_id")} if hh.get("home_id") else set())
    if "car" in want:
        try:
            from systems.vehicles import household_car
            car = household_car(world, subject.get("household_id"))
            if car:
                return car
        except Exception:                                 # noqa: BLE001
            pass
    for p in world.get("props") or []:
        if p.get("building_id") not in homes:
            continue
        name = f"{p.get('name', '')} {p.get('template', '')}".lower().replace("_", " ")
        if any(re.search(rf"\b{re.escape(w)}", name) for w in want):
            return p
    return None


def _is_authority(world, source, subject):
    if (subject.get("age") or 99) >= 18:
        return False
    return subject.get("id") in (source.get("dependents") or []) or source.get("id") in (subject.get("parents") or [])


def parse_stakes(text, world, source, subject):
    out = []
    for part in re.split(r"\s*(?:,|\band\b|\balso\b)\s*(?=(?:i'?ll|i will|you'?ll|you will|no |take|i'?m|the deal|you'?re))",
                         str(text or "").strip(), flags=re.I):
        low = part.lower().strip()
        if not low:
            continue
        stake = {"kind": "other", "text": part.strip()}
        dur = parse_deadline(low, {**world, "tick": 0})
        for_s = dur if dur and dur > 0 and re.search(r"\bfor\b|\bweeks?\b|\bdays?\b", low) else None
        if re.search(r"\bground", low):
            stake.update(kind="grounding", contract_type="grounding", for_s=for_s or DEFAULT_BAN_S)
        elif re.search(r"\bcurfew", low):
            m = re.search(r"(\d{1,2})(?:[:.](\d{2}))?\s*(pm|am)?", low)
            hh = int(m.group(1)) + (12 if m and m.group(3) == "pm" and int(m.group(1)) < 12 else 0) if m else 21
            stake.update(kind="curfew", contract_type="curfew", curfew=f"{hh:02d}:{int(m.group(2) or 0) if m else 0:02d}",
                         for_s=for_s or DEFAULT_BAN_S)
        elif re.search(r"\b(deal|arrangement|agreement)('s| is)? (off|over|done)|\bi'?ll stop\b|\bno more (lifts?|rides?|money|allowance)",
                       low):
            k = _find_contract(world, source, subject, low)
            stake.update(kind="contract_end", contract_id=(k or {}).get("id"))
            if not k:
                stake["kind"] = "other"
        elif re.search(r"\byou'?ll have to\b|\byou will have to\b|\byou'?ll (do|be doing)\b|\bfrom now on you\b", low):
            ob = re.sub(r"^.*?\b(you'?ll have to|you will have to|you'?ll|from now on you)\s*", "", low).strip(" .")
            stake.update(kind="contract", obligation=ob or low)
        else:
            prop = None
            if re.search(r"\b(take|taking|confiscat|lose|no (more )?|can'?t use|won'?t (get|be allowed)|without)\b", low):
                item = _find_item(world, source, subject, low)
                if item:
                    stake.update(kind="item", item_id=item["id"], item_name=item.get("name"))
                else:
                    prop = _find_prop(world, source, subject, low)
                    if prop:
                        stake.update(kind="prop", prop_id=prop["id"], prop_name=prop.get("name") or prop.get("template"),
                                     for_s=for_s or DEFAULT_BAN_S)
        out.append(stake)
    return out or [{"kind": "other", "text": str(text or "").strip()}]


def _find_contract(world, source, subject, low):
    try:
        from social.contracts import between
        ks = between(world, [source["id"], subject["id"]])
    except Exception:                                     # noqa: BLE001
        return None
    ws = set(_words(low))
    best = max(ks, key=lambda k: len(ws & set(_words(k.get("title")))), default=None) if ks else None
    return best


def parse(text, world, source, subject):
    """'clean your room; 3 times; by Sunday; or I take back the car keys' (or the same in a sentence)."""
    raw = str(text or "").strip()
    parts = [p.strip() for p in raw.split(";") if p.strip()]
    if len(parts) >= 2:
        cond_txt = parts[0]
        stake_txt = next((p for p in parts[1:] if re.match(r"^(or|else|otherwise|if not)\b", p, re.I)), parts[-1])
        rest = " ".join(p for p in parts[1:] if p is not stake_txt)
    else:
        m = re.split(r"\s*,?\s*\b(?:or else|otherwise|or|if not|if you don'?t)\b\s*,?\s*", raw, maxsplit=1, flags=re.I)
        cond_txt, stake_txt = m[0], (m[1] if len(m) > 1 else "")
        rest = cond_txt
    stake_txt = re.sub(r"^(or|else|otherwise|if not)\s+", "", stake_txt, flags=re.I)
    cond_clean = re.sub(r"\b(\d+|once|twice|three|four|five)\s*(times|x)\b|\b(by|before|until|within|in)\s+.*$", "",
                        cond_txt, flags=re.I).strip(" ,.")
    times = parse_times(f"{cond_txt} {rest}")
    expires = parse_deadline(f"{cond_txt} {rest}", world)
    if times is None:                                     # "every day": each day until the deadline (a week if none)
        expires = expires or world.get("tick", 0) + 7 * 86400
        times = max(1, round((expires - world.get("tick", 0)) / 86400))
    return {"condition": parse_condition(cond_clean or cond_txt, world, source, subject), "times": times,
            "expires_tick": expires, "stakes": parse_stakes(stake_txt, world, source, subject)}


# ── saying it ────────────────────────────────────────────────────────────────────────────────────────────────────

def summary(world, d, for_id=None):
    chars = _chars(world)
    src, sub = chars.get(d["source_id"]), chars.get(d["subject_id"])
    cond = d["condition"]["text"]
    times = f" {d['times']} times" if d["times"] > 1 and d["condition"]["kind"] != "stop" else ""
    when = ""
    if d.get("expires_tick"):
        left_h = max(0, (d["expires_tick"] - world.get("tick", 0)) / 3600)
        when = f" within {left_h:.0f} hours" if left_h < 36 else f" within {left_h / 24:.0f} days"
    stakes = "; ".join(s.get("text") or s["kind"] for s in d["stakes"])
    prog = f" ({d['done']}/{d['times']} done)" if d["condition"]["kind"] != "stop" and d["state"] == "active" else ""
    return f"{cond}{times}{when} -- or {stakes}{prog}"


def _near(a, b):
    if a.get("off_grid") or b.get("off_grid") or a.get("building_id") != b.get("building_id"):
        return False
    if ((b.get("activity") or {}).get("type") or "") in ("sleep", "nap"):
        return False
    return abs((a.get("x") or 0) - (b.get("x") or 0)) + abs((a.get("y") or 0) - (b.get("y") or 0)) <= EARSHOT


def issue(world, source, subject, text):
    """issue_ultimatum: it stands from the moment the subject is told."""
    if not source or not subject or source is subject:
        return None
    mine = [d for d in store(world).values() if d["source_id"] == source["id"] and d["state"] in ("unannounced", "active")]
    if len(mine) >= MAX_ACTIVE_PER_SOURCE:
        _tell(source, "You've already got enough ultimatums going -- see them through first.")
        return None
    p = parse(text, world, source, subject)
    d = {"id": f"cd_{uuid.uuid4().hex[:8]}", "source_id": source["id"], "subject_id": subject["id"],
         "text": str(text or "")[:240], "condition": p["condition"], "times": p["times"], "done": 0,
         "expires_tick": p["expires_tick"], "stakes": p["stakes"], "state": "unannounced", "response": None,
         "created_tick": world.get("tick", 0), "informed_tick": None, "ended_tick": None, "log": []}
    store(world)[d["id"]] = d
    if _near(source, subject):
        inform(world, d, how="in person")
    else:
        _tell(source, f"Your ultimatum to {_first(subject)} isn't in effect until {_pron(subject)} hears it -- tell "
                      f"{_obj(subject)} (in person, or call or text).")
        try:
            from brain.intentions import add_intention
            add_intention(source, {"type": f"tell_ultimatum_{d['id']}", "source": "ultimatum", "category": "social",
                                   "priority": 60, "target": subject["id"],
                                   "reason": f"Tell {_first(subject)} your ultimatum: {summary(world, d)}."})
        except Exception:                                 # noqa: BLE001
            pass
    return d


def inform(world, d, how="in person"):
    """Told: from now on it counts."""
    if d["state"] != "unannounced":
        return
    chars = _chars(world)
    src, sub = chars.get(d["source_id"]), chars.get(d["subject_id"])
    if not src or not sub:
        return
    d["state"] = "active"
    d["informed_tick"] = world.get("tick", 0)
    d["log"].append({"tick": world.get("tick", 0), "what": f"told ({how})"})
    from brain.memory import store_memory
    store_memory(sub, f"{_first(src)} gave me an ultimatum: {summary(world, d)}.", importance=0.7,
                 tags=["ultimatum", "conflict"], tick=world.get("tick", 0), source="social")
    store_memory(src, f"I gave {_first(sub)} an ultimatum: {summary(world, d)}.", importance=0.55,
                 tags=["ultimatum"], tick=world.get("tick", 0), source="social")
    _tell(sub, f"{_first(src)} has given you an ultimatum: {summary(world, d)}. Will you go along with it? "
               f"(respond_to_ultimatum: comply or defy)")
    try:
        from brain.intentions import remove_intention
        remove_intention(src, f"tell_ultimatum_{d['id']}")
        from brain.cognition_scheduler import wake_character
        wake_character(sub, world, "ultimatum", {"line": f"{_first(src)} just gave you an ultimatum."})
    except Exception:                                     # noqa: BLE001
        pass
    if d["condition"]["kind"] != "stop":
        _strain(world, sub, src, 2)


def respond(world, subject, d, answer):
    """comply: it goes on their own to-do list as an expectation. defy: they won't."""
    if d["state"] != "active" or d["subject_id"] != subject["id"]:
        return
    src = _chars(world).get(d["source_id"])
    comply = bool(re.search(r"\b(comply|yes|ok|okay|fine|agree|will|accept|go along|do it)\b", str(answer or ""), re.I)) \
        and not re.search(r"\b(no|won'?t|refuse|defy|never|not)\b", str(answer or ""), re.I)
    d["response"] = "comply" if comply else "defy"
    d["log"].append({"tick": world.get("tick", 0), "what": d["response"]})
    from brain.memory import store_memory
    if comply:
        _expect(world, subject, d)
        store_memory(subject, f"I decided to go along with {_first(src)}'s ultimatum ({d['condition']['text']}).",
                     importance=0.45, tags=["ultimatum"], tick=world.get("tick", 0), source="internal")
    else:
        store_memory(subject, f"I won't go along with {_first(src)}'s ultimatum ({d['condition']['text']}).",
                     importance=0.5, tags=["ultimatum", "conflict"], tick=world.get("tick", 0), source="internal")
        if src:
            _tell(src, f"{_first(subject)} isn't going along with your ultimatum ({d['condition']['text']}).")
            _strain(world, src, subject, 2)


def _expect(world, c, d):
    """The matching expectation on the subject's own list: pressing as the deadline nears, met by doing it."""
    if d["condition"]["kind"] == "stop":
        return
    from systems.expectations import synthesize_expectation
    eid = f"ultimatum_{d['id']}"
    cadence = "daily" if d["times"] > 1 and d.get("expires_tick") and \
        (d["expires_tick"] - world.get("tick", 0)) >= d["times"] * 86400 * 0.8 else "once"
    e = synthesize_expectation(c, eid, cadence, "obligation", True, blame_ids=[],
                               grievance_event_type="ultimatum")
    src = _chars(world).get(d["source_id"])
    e["label"] = f"{d['condition']['text']} ({_first(src)}'s ultimatum, {d['done']}/{d['times']})"
    e["owed_to"] = [d["source_id"]]
    e["ultimatum_id"] = d["id"]
    if d.get("expires_tick"):
        e["window_start_tick"] = world.get("tick", 0)
        e["window_end_tick"] = d["expires_tick"]
    d["expectation_id"] = eid


def _drop_expectation(world, d):
    sub = _chars(world).get(d["subject_id"])
    eid = d.get("expectation_id")
    if sub and eid:
        (sub.get("expectations") or {}).pop(eid, None)
        try:
            from brain.intentions import remove_intention
            remove_intention(sub, f"expectation:{eid}")
        except Exception:                                 # noqa: BLE001
            pass


def withdraw(world, source, d):
    if d["state"] not in ("unannounced", "active") or d["source_id"] != source["id"]:
        return
    d["state"] = "withdrawn"
    d["ended_tick"] = world.get("tick", 0)
    _drop_expectation(world, d)
    sub = _chars(world).get(d["subject_id"])
    if sub and d.get("informed_tick"):
        _tell(sub, f"{_first(source)} dropped the ultimatum ({d['condition']['text']}).")
    try:
        from brain.intentions import remove_intention
        remove_intention(source, f"tell_ultimatum_{d['id']}")
    except Exception:                                     # noqa: BLE001
        pass


# ── counting ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _count(world, d, how):
    d["done"] += 1
    d["log"].append({"tick": world.get("tick", 0), "what": how})
    sub = _chars(world).get(d["subject_id"])
    eid = d.get("expectation_id")
    if sub and eid and (sub.get("expectations") or {}).get(eid):
        from systems.expectations import satisfy_expectation
        e = sub["expectations"][eid]
        satisfy_expectation(sub, eid, world)
        e["label"] = f"{d['condition']['text']} ({_first(_chars(world).get(d['source_id']))}'s ultimatum, {d['done']}/{d['times']})"
        if d["done"] < d["times"]:
            e["status"] = "pending"
            e["satisfied_this_period"] = e.get("cadence") == "daily"
    if d["done"] >= d["times"]:
        _met(world, d)


def _met(world, d):
    d["state"] = "met"
    d["ended_tick"] = world.get("tick", 0)
    _drop_expectation(world, d)
    chars = _chars(world)
    src, sub = chars.get(d["source_id"]), chars.get(d["subject_id"])
    from brain.memory import store_memory
    if sub:
        store_memory(sub, f"I did what {_first(src)} demanded ({d['condition']['text']}).", importance=0.45,
                     tags=["ultimatum"], tick=world.get("tick", 0), source="internal")
    if src:
        _tell(src, f"{_first(sub)} has done what your ultimatum asked ({d['condition']['text']}).")
        store_memory(src, f"{_first(sub)} met my ultimatum ({d['condition']['text']}).", importance=0.45,
                     tags=["ultimatum"], tick=world.get("tick", 0), source="internal")


def _same_period(world, d, key):
    k = f"{key}:{_day(world)}"
    if k in (d.get("_counted") or []):
        return True
    d.setdefault("_counted", []).append(k)
    del d["_counted"][:-40]
    return False


def _day(world):
    cal = world.get("calendar") or {}
    return f"{cal.get('year')}-{cal.get('month')}-{cal.get('day')}"


def on_activity_finished(data, world):
    sub_id = (data or {}).get("character_id")
    t = (data or {}).get("activity_type")
    if not sub_id or not t:
        return
    for d in list(store(world).values()):
        if d["state"] != "active" or d["subject_id"] != sub_id:
            continue
        cond = d["condition"]
        if cond["kind"] in ("activity", "leisure") and (t in (cond.get("activities") or [])
                                                        or (cond["kind"] == "leisure" and set(t.split("_")) & set(cond.get("about") or []))):
            if not _same_period(world, d, t) or d["times"] == 1:
                _count(world, d, f"did {t.replace('_', ' ')}")


def on_activity_started(data, world):
    sub_id = (data or {}).get("character_id")
    t = (data or {}).get("activity_type")
    for d in list(store(world).values()):
        if d["state"] == "active" and d["subject_id"] == sub_id and d["condition"]["kind"] == "stop" \
                and t in (d["condition"].get("activities") or []):
            d["log"].append({"tick": world.get("tick", 0), "what": f"did {t.replace('_', ' ')}"})
            fail(world, d, f"{_first(_chars(world).get(sub_id))} did it anyway ({t.replace('_', ' ')})")


_SORRY = re.compile(r"\b(sorry|apolog|my fault|i was wrong|forgive me)\b", re.I)
_FORGIVE = re.compile(r"\b(forgive|forgiveness|can you ever|pardon)\b", re.I)


def on_speech(data, world):
    sp_id, to_id = (data or {}).get("character_id"), (data or {}).get("target_id")
    text = str((data or {}).get("utterance") or "")
    if not sp_id or not to_id:
        return
    for d in list(store(world).values()):
        if d["state"] == "unannounced" and d["source_id"] == sp_id and d["subject_id"] == to_id:
            inform(world, d, how=(data or {}).get("medium") or "in person")
            continue
        if d["state"] != "active" or d["subject_id"] != sp_id:
            continue
        cond = d["condition"]
        if cond.get("target_id") and cond["target_id"] != to_id:
            continue
        hit = False
        if cond["kind"] == "sorry":
            hit = bool(_SORRY.search(text))
        elif cond["kind"] == "forgiveness":
            hit = bool(_FORGIVE.search(text))
        elif cond["kind"] in ("talk", "confront"):
            about = set(cond.get("about") or [])
            hit = not about or bool(about & set(_words(text)))
        if hit and not _same_period(world, d, f"say:{to_id}"):
            _count(world, d, f"said it to {_first(_chars(world).get(to_id))}")


def _poll(world, d):
    """What can only be seen by looking: a day at work, an expectation met, a trip out."""
    sub = _chars(world).get(d["subject_id"])
    if not sub:
        return
    cond = d["condition"]
    if cond["kind"] == "work":
        if sub.get("off_grid") and str(sub.get("off_grid_reason") or "").startswith("work") \
                and not _same_period(world, d, "work"):
            _count(world, d, "went to work")
    elif cond["kind"] == "expectation":
        e = (sub.get("expectations") or {}).get(cond.get("expectation")) or {}
        last = e.get("last_satisfied_tick") or 0
        if last > max(d.get("informed_tick") or 0, d.get("_last_exp_tick") or 0):
            d["_last_exp_tick"] = last
            _count(world, d, f"{cond.get('expectation', '').replace('_', ' ')}")
    elif cond["kind"] == "leisure":
        reason = str(sub.get("off_grid_reason") or "")
        if sub.get("off_grid") and reason.split(":")[0] in ("leisure", "event", "watch", "gym") and \
                (not cond.get("about") or set(_words(reason.replace(":", " ").replace("_", " "))) & set(cond["about"])) \
                and not _same_period(world, d, f"out:{reason}"):
            _count(world, d, f"went out ({reason})")


# ── failing, and what it costs ───────────────────────────────────────────────────────────────────────────────────

def fail(world, d, why="the time ran out"):
    if d["state"] != "active":
        return
    d["state"] = "failed"
    d["ended_tick"] = world.get("tick", 0)
    d["log"].append({"tick": world.get("tick", 0), "what": f"failed: {why}"})
    _drop_expectation(world, d)
    chars = _chars(world)
    src, sub = chars.get(d["source_id"]), chars.get(d["subject_id"])
    done = [apply_stake(world, d, s) for s in d["stakes"]]
    done = [x for x in done if x]
    from brain.memory import store_memory
    if sub:
        store_memory(sub, f"I didn't meet {_first(src)}'s ultimatum ({d['condition']['text']})"
                          + (f" -- {'; '.join(done)}" if done else "") + ".", importance=0.65,
                     tags=["ultimatum", "conflict"], tick=world.get("tick", 0), source="social")
        _tell(sub, f"You didn't meet {_first(src)}'s ultimatum ({d['condition']['text']})"
                   + (f": {'; '.join(done)}" if done else "") + ".")
    if src:
        store_memory(src, f"{_first(sub)} didn't meet my ultimatum ({d['condition']['text']})"
                          + (f" -- {'; '.join(done)}" if done else "") + ".", importance=0.6,
                     tags=["ultimatum", "conflict"], tick=world.get("tick", 0), source="social")
        others = [s for s in d["stakes"] if s["kind"] == "other"]
        _tell(src, f"{_first(sub)} didn't meet your ultimatum ({d['condition']['text']})."
                   + (f" You said: {others[0]['text']} -- time to follow through." if others else ""))
        if others:
            try:
                from brain.intentions import add_intention
                add_intention(src, {"type": f"follow_through_{d['id']}", "source": "ultimatum", "category": "social",
                                    "priority": 65, "target": d["subject_id"],
                                    "reason": f"Follow through on your ultimatum to {_first(sub)}: {others[0]['text']}."})
            except Exception:                             # noqa: BLE001
                pass
    if src and sub:
        _strain(world, src, sub, 4)
        _strain(world, sub, src, 3)


def apply_stake(world, d, s):
    """Put the consequence in effect; returns what happened, said plainly (or None)."""
    chars = _chars(world)
    src, sub = chars.get(d["source_id"]), chars.get(d["subject_id"])
    if not src or not sub:
        return None
    k = s["kind"]
    try:
        if k == "item":
            return _take_back(world, src, sub, s.get("item_id"))
        if k == "prop":
            until = world.get("tick", 0) + int(s.get("for_s") or DEFAULT_BAN_S)
            sub.setdefault("prop_bans", {})[s["prop_id"]] = {"until": until, "by": src["id"], "name": s.get("prop_name"),
                                                             "why": d["condition"]["text"]}
            days = max(1, round((until - world.get("tick", 0)) / 86400))
            return f"{_first(sub)} can't use the {s.get('prop_name') or 'it'} for {days} days"
        if k == "contract_end":
            from social.contracts import get, terminate
            kk = get(world, s.get("contract_id"))
            if kk:
                terminate(world, kk, "terminated")
                return f"the agreement \"{kk.get('title')}\" is off"
            return None
        if k in ("grounding", "curfew"):
            if not _is_authority(world, src, sub):
                return None
            from systems.social_contracts import create_authority_contract
            params = {"curfew_time": s.get("curfew")} if k == "curfew" else {}
            create_authority_contract(src["id"], sub["id"], k, params, world, expires_ticks=int(s.get("for_s") or DEFAULT_BAN_S))
            return f"{_first(sub)} is {'grounded' if k == 'grounding' else 'on a curfew'}"
        if k == "contract":
            from social.contracts import create
            create(world, [src["id"], sub["id"]], [{"responsible_party": sub["id"], "obligation": s.get("obligation") or s["text"],
                                                   "asked_by": src["id"]}],
                   title=(s.get("obligation") or s["text"])[:80], created_by=src["id"],
                   description=f"imposed after the ultimatum: {d['condition']['text']}")
            return f"{_first(sub)} now has to {s.get('obligation') or s['text']}"
    except Exception as exc:                              # noqa: BLE001
        print(f"[conditional_demands] stake {k} {d['id']}: {exc!r}")
        return None
    return None


def _take_back(world, src, sub, item_id):
    from systems.personal_items import add_item
    it = None
    for i in list(sub.get("inventory") or []):
        if i.get("id") == item_id:
            sub["inventory"].remove(i)
            it = i
    for i in list(sub.get("closet") or []):
        if i.get("id") == item_id:
            sub["closet"].remove(i)
            it = i
    for slot, i in list((sub.get("worn") or {}).items()):
        if i and i.get("id") == item_id:
            sub["worn"][slot] = None
            it = i
            from systems.clothing import recompute_nudity_state
            recompute_nudity_state(sub)
    if not it:
        return None
    it.pop("loan", None)
    it["location"] = "pocket"
    it["confiscated_from"] = sub["id"] if it.get("owner_id") == sub["id"] else None
    if it.get("slot"):
        src.setdefault("closet", []).append(dict(it, location="closet"))
    else:
        add_item(src, it)
    return f"{_first(src)} took back the {str(it.get('name') or 'item').lower()}"


def prop_banned(c, world, prop_id):
    """A ban from an ultimatum still in force on this prop? (activities and travel check it)"""
    ban = (c.get("prop_bans") or {}).get(prop_id)
    if not ban:
        return None
    if world.get("tick", 0) > ban.get("until", 0):
        c["prop_bans"].pop(prop_id, None)
        return None
    return ban


def _strain(world, a, b, amount):
    """An ultimatum costs a little goodwill (a's toward b)."""
    try:
        from brain.relationships import ensure_relationship
        r = ensure_relationship(a, b["id"])
        r["friendship"] = max(-100, (r.get("friendship") or 0) - amount)
        r["trust"] = max(-100, (r.get("trust") or 0) - amount / 2)
    except Exception:                                     # noqa: BLE001
        pass


def _tell(c, line):
    if c is not None:
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)


# ── the sweep ────────────────────────────────────────────────────────────────────────────────────────────────────

def sweep(world, entry=None):
    tick = world.get("tick", 0)
    for did, d in list(store(world).items()):
        if d["state"] == "active":
            _poll(world, d)
            if d["state"] == "active" and d.get("expires_tick") and tick > d["expires_tick"]:
                if d["condition"]["kind"] == "stop":
                    _met(world, d)                         # they held off until the end
                else:
                    fail(world, d)
        elif d["state"] == "unannounced" and tick - d["created_tick"] > 3 * 86400:
            d["state"] = "withdrawn"                       # never said: it never was
            d["ended_tick"] = tick
        elif d["state"] in ("met", "failed", "withdrawn") and tick - (d.get("ended_tick") or tick) > 30 * 86400:
            store(world).pop(did, None)


# ── for the prompt ───────────────────────────────────────────────────────────────────────────────────────────────

def prompt_line(c, world):
    """Their ultimatums, both ways."""
    chars = _chars(world)
    out = []
    for d in store(world).values():
        if d["state"] not in ("unannounced", "active"):
            continue
        if d["subject_id"] == c.get("id") and d["state"] == "active":
            src = chars.get(d["source_id"])
            ans = {"comply": "you're going along with it", "defy": "you've refused"}.get(d.get("response"),
                                                                                           "you haven't decided whether to go along with it (respond_to_ultimatum)")
            out.append(f"{_first(src)}'s ultimatum to you: {summary(world, d)}; {ans}.")
        elif d["source_id"] == c.get("id"):
            sub = chars.get(d["subject_id"])
            if d["state"] == "unannounced":
                out.append(f"Your ultimatum to {_first(sub)} (not told yet -- it counts once {_pron(sub)} hears it): "
                           f"{summary(world, d)}.")
            else:
                ans = {"comply": f"{_pron(sub)}'s going along with it", "defy": f"{_pron(sub)} refused"}.get(
                    d.get("response"), f"{_pron(sub)} hasn't said")
                out.append(f"Your ultimatum to {_first(sub)}: {summary(world, d)}; {ans}.")
    bans = [b for pid, b in (c.get("prop_bans") or {}).items() if b.get("until", 0) >= world.get("tick", 0)]
    for b in bans[:2]:
        out.append(f"You're not allowed to use the {b.get('name') or 'it'} ({_first(chars.get(b.get('by')))}'s "
                   f"ultimatum).")
    return " ".join(out) or None


def mine(world, c, as_source=None):
    out = []
    for d in store(world).values():
        if d["state"] not in ("unannounced", "active"):
            continue
        if as_source is True and d["source_id"] != c.get("id"):
            continue
        if as_source is False and d["subject_id"] != c.get("id"):
            continue
        if as_source is None and c.get("id") not in (d["source_id"], d["subject_id"]):
            continue
        out.append(d)
    return out


def pick(world, c, words, as_source):
    """The demand the action means: by the other person's name, or the only one."""
    ds = mine(world, c, as_source)
    if not ds:
        return None
    other = _person_named(world, words, exclude={c.get("id")})
    if other:
        key = "subject_id" if as_source else "source_id"
        ds = [d for d in ds if d[key] == other["id"]] or ds
    return ds[-1]


def route(c, world, action_type, action):
    """issue_ultimatum | respond_to_ultimatum | withdraw_ultimatum | enforce_ultimatum."""
    target = action.get("target") or action.get("target_id") or ""
    words = action.get("about") or action.get("detail") or action.get("reason") or ""
    chars = _chars(world)
    if action_type == "issue_ultimatum":
        sub = chars.get(target) or _person_named(world, target, exclude={c.get("id")}) or \
            _person_named(world, words, exclude={c.get("id")})
        if not sub:
            _tell(c, "Who is the ultimatum for? (issue_ultimatum | person | what they must do; how often; by when; or what)")
            return None
        return issue(world, c, sub, words)
    if action_type == "respond_to_ultimatum":
        d = pick(world, c, f"{target} {words}", as_source=False)
        if d:
            respond(world, c, d, f"{words} {target}")
        return d
    if action_type == "withdraw_ultimatum":
        d = pick(world, c, f"{target} {words}", as_source=True)
        if d:
            withdraw(world, c, d)
        return d
    if action_type == "enforce_ultimatum":
        d = pick(world, c, f"{target} {words}", as_source=True)
        if d and d["state"] == "active":
            fail(world, d, why=f"{_first(c)} called it")
        return d
    return None


from core import scheduler as _scheduler            # noqa: E402
from core.event_bus import subscribe as _subscribe  # noqa: E402

_scheduler.register_recurring(OWNER, sweep, SWEEP_EVERY, offset=17)
_subscribe("activity_finished", on_activity_finished)
_subscribe("activity_started", on_activity_started)
_subscribe("speech_spoken", on_speech)
