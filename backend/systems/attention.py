"""
systems/attention.py -- how much an activity takes of someone's attention and senses, the sounds activities make, and
how loud a room is: together they decide whether something said (or a sound) is actually heard.

The user (2026-12-10): "activities in their templates [should] say how much focus is required but also what senses
will be the more affected ... assign sounds to individual steps of activities, such as flushing the toilet should make a
flush sound ... and play only once, while using a tap should produce a sustained sound for the duration ... whenever
checking if something is heard we should measure the ambient volume in the room ... and take into account any
penalties on hearing caused by current activities."

ATTENTION -- per activity: {"focus": 0-1, "hearing": 0-1, "sight": 0-1}. focus = how absorbing it is; hearing/sight =
  how much it dulls that sense (water running over your ears in the shower, headphones-loud music). The defaults are
  below; an activity's own template (systems/activities.py ACTIVITIES[type]["attention"]) overrides them.
SOUNDS -- per activity, per step: [{"phase": "using" | "finishing" | "walking", "sound", "volume", "mode": "once" |
  "sustained"}]. "once" is a one-off sound when the step begins (the flush: brain/perception.py emit_ambient_sound);
  "sustained" sounds for as long as the step lasts (c["active_sound"], heard like a prop's active_sound). Template
  key ACTIVITIES[type]["sounds"] overrides.
LOUDNESS -- room_loudness(world, c): every sound in their room (people talking, sustained activity sounds, a TV, the
  one-off sounds still ringing out), each by its volume and distance, combined: 0 silent .. 1 deafening.
HEARING -- adjust(c, world, clarity, source_level): what perception worked out from distance and walls, cut down by
  the activity's hearing penalty, by being absorbed (focus), and by the room's noise masking anything not louder than
  it. Used by brain/perception.py (speech and sounds), systems/conversation_reach.py (talking to someone) and
  systems/tv_news.py (who in the room catches the news).
"""

from core import scheduler

ATTENTION = {
    # sleep is handled apart (perception's sleep gate)
    "take_shower": {"focus": 0.3, "hearing": 0.6, "sight": 0.5},
    "masturbate_in_shower": {"focus": 0.7, "hearing": 0.6, "sight": 0.5},
    "wash_dishes": {"focus": 0.3, "hearing": 0.3, "sight": 0.2},
    "wash_hands": {"focus": 0.1, "hearing": 0.2, "sight": 0.0},
    "wash_up": {"focus": 0.2, "hearing": 0.3, "sight": 0.1},
    "brush_teeth": {"focus": 0.2, "hearing": 0.2, "sight": 0.0},
    "shave": {"focus": 0.4, "hearing": 0.2, "sight": 0.2},
    "use_toilet": {"focus": 0.2, "hearing": 0.1, "sight": 0.3},
    "use_toilet_bowels": {"focus": 0.3, "hearing": 0.1, "sight": 0.3},
    "cook_recipe": {"focus": 0.5, "hearing": 0.2, "sight": 0.2},
    "cook_together": {"focus": 0.4, "hearing": 0.2, "sight": 0.2},
    "heat_meal": {"focus": 0.1, "hearing": 0.1, "sight": 0.0},
    "clean_floors": {"focus": 0.3, "hearing": 0.6, "sight": 0.1},
    "clean_house": {"focus": 0.3, "hearing": 0.3, "sight": 0.1},
    "dust_and_wipe": {"focus": 0.2, "hearing": 0.0, "sight": 0.1},
    "do_laundry": {"focus": 0.2, "hearing": 0.1, "sight": 0.0},
    "watch_tv": {"focus": 0.5, "hearing": 0.3, "sight": 0.6},
    "watch_movie": {"focus": 0.7, "hearing": 0.3, "sight": 0.6},
    "watch_movie_together": {"focus": 0.6, "hearing": 0.3, "sight": 0.6},
    "masturbate_to_porn_tv": {"focus": 0.8, "hearing": 0.3, "sight": 0.7},
    "listen_to_music": {"focus": 0.4, "hearing": 0.5, "sight": 0.0},
    "read_book": {"focus": 0.7, "hearing": 0.2, "sight": 0.6},
    "read_newspaper": {"focus": 0.5, "hearing": 0.1, "sight": 0.5},
    "study": {"focus": 0.8, "hearing": 0.2, "sight": 0.6},
    "do_homework": {"focus": 0.7, "hearing": 0.1, "sight": 0.5},
    "write": {"focus": 0.7, "hearing": 0.1, "sight": 0.5},
    "journal": {"focus": 0.6, "hearing": 0.1, "sight": 0.4},
    "make_drawing": {"focus": 0.7, "hearing": 0.1, "sight": 0.6},
    "paint": {"focus": 0.7, "hearing": 0.1, "sight": 0.6},
    "browse_phone": {"focus": 0.6, "hearing": 0.2, "sight": 0.7},
    "doomscroll": {"focus": 0.7, "hearing": 0.3, "sight": 0.8},
    "browse_news": {"focus": 0.5, "hearing": 0.1, "sight": 0.6},
    "texting": {"focus": 0.5, "hearing": 0.1, "sight": 0.6},
    "text_person": {"focus": 0.5, "hearing": 0.1, "sight": 0.6},
    "phone_call": {"focus": 0.6, "hearing": 0.6, "sight": 0.2},
    "call_person": {"focus": 0.6, "hearing": 0.6, "sight": 0.2},
    "work_phone_call": {"focus": 0.7, "hearing": 0.6, "sight": 0.2},
    "work_video_call": {"focus": 0.8, "hearing": 0.7, "sight": 0.6},
    "work_from_home": {"focus": 0.7, "hearing": 0.2, "sight": 0.5},
    "pay_bills": {"focus": 0.6, "hearing": 0.1, "sight": 0.4},
    "fill_form": {"focus": 0.6, "hearing": 0.1, "sight": 0.4},
    "practice_skill": {"focus": 0.7, "hearing": 0.2, "sight": 0.4},
    "meditate": {"focus": 0.7, "hearing": 0.3, "sight": 0.8},
    "daydream": {"focus": 0.4, "hearing": 0.3, "sight": 0.3},
    "reflect": {"focus": 0.5, "hearing": 0.2, "sight": 0.2},
    "argue": {"focus": 0.8, "hearing": 0.4, "sight": 0.3},
    "fight": {"focus": 0.9, "hearing": 0.6, "sight": 0.3},
    "cry": {"focus": 0.6, "hearing": 0.4, "sight": 0.4},
    "party": {"focus": 0.4, "hearing": 0.6, "sight": 0.2},
    "exercise": {"focus": 0.4, "hearing": 0.2, "sight": 0.1},
    "jog": {"focus": 0.3, "hearing": 0.2, "sight": 0.0},
    "eat_meal": {"focus": 0.2, "hearing": 0.0, "sight": 0.0},
    "family_dinner": {"focus": 0.2, "hearing": 0.0, "sight": 0.0},
    "sit_and_relax": {"focus": 0.1, "hearing": 0.0, "sight": 0.0},
}
DEFAULT_ATTENTION = {"focus": 0.2, "hearing": 0.0, "sight": 0.0}

SOUNDS = {
    "use_toilet": [{"phase": "finishing", "sound": "toilet flushing", "volume": "medium", "mode": "once"}],
    "use_toilet_bowels": [{"phase": "finishing", "sound": "toilet flushing", "volume": "medium", "mode": "once"}],
    "masturbate_on_toilet": [{"phase": "finishing", "sound": "toilet flushing", "volume": "medium", "mode": "once"}],
    "take_shower": [{"phase": "using", "sound": "shower running", "volume": "medium", "mode": "sustained"}],
    "masturbate_in_shower": [{"phase": "using", "sound": "shower running", "volume": "medium", "mode": "sustained"}],
    "wash_dishes": [{"phase": "using", "sound": "tap running, dishes clinking", "volume": "medium", "mode": "sustained"}],
    "wash_hands": [{"phase": "using", "sound": "tap running", "volume": "low", "mode": "sustained"}],
    "wash_up": [{"phase": "using", "sound": "tap running", "volume": "low", "mode": "sustained"}],
    "brush_teeth": [{"phase": "using", "sound": "tap running", "volume": "low", "mode": "sustained"}],
    "drink_water": [{"phase": "using", "sound": "tap running", "volume": "low", "mode": "sustained"}],
    "cook_recipe": [{"phase": "using", "sound": "pans sizzling", "volume": "low", "mode": "sustained"}],
    "cook_together": [{"phase": "using", "sound": "pans sizzling", "volume": "low", "mode": "sustained"}],
    "heat_meal": [{"phase": "using", "sound": "microwave humming", "volume": "low", "mode": "sustained"},
                  {"phase": "finishing", "sound": "microwave beeping", "volume": "medium", "mode": "once"}],
    "start_microwave": [{"phase": "using", "sound": "microwave humming", "volume": "low", "mode": "sustained"}],
    "take_out_of_microwave": [{"phase": "using", "sound": "microwave beeping", "volume": "medium", "mode": "once"}],
    "clean_floors": [{"phase": "using", "sound": "vacuum cleaner", "volume": "high", "mode": "sustained"}],
    "do_laundry": [{"phase": "using", "sound": "washing machine", "volume": "medium", "mode": "sustained"}],
    "load_dishwasher": [{"phase": "using", "sound": "dishes clattering", "volume": "low", "mode": "sustained"}],
    "listen_to_music": [{"phase": "using", "sound": "music playing", "volume": "medium", "mode": "sustained"}],
    "watch_movie_together": [{"phase": "using", "sound": "a film playing", "volume": "medium", "mode": "sustained"}],
    "party": [{"phase": "using", "sound": "loud music and voices", "volume": "loud", "mode": "sustained"}],
    "argue": [{"phase": "using", "sound": "raised voices", "volume": "high", "mode": "sustained"}],
    "fight": [{"phase": "using", "sound": "shouting and crashing", "volume": "loud", "mode": "sustained"}],
    "cry": [{"phase": "using", "sound": "sobbing", "volume": "low", "mode": "sustained"}],
    "take_out_trash": [{"phase": "finishing", "sound": "a bin lid banging", "volume": "medium", "mode": "once"}],
    "exercise": [{"phase": "using", "sound": "heavy breathing and thuds", "volume": "low", "mode": "sustained"}],
}

# ── what a sound is like: how alarming, how easy to tell what (and where) it is ────────────────────────────────────
# The user (2026-12-10): "yelling, profanity and reactions to pain should mean the more attention ... sounds should also
# have a value that says ... if it is alarming and to what level, and also whether a sound is more or less easy to
# identify or hard to place." alarm 0-1: an alarming sound cuts through focus, noise and dulled hearing, and gets
# thought about (consider); identify 0-1: a hard-to-identify sound, or one only faintly heard, is perceived as a vague
# noise with no clear direction.
SOUND_TRAITS = {
    "toilet flushing": (0.0, 0.95), "shower running": (0.0, 0.85), "tap running": (0.0, 0.8),
    "tap running, dishes clinking": (0.0, 0.8), "pans sizzling": (0.0, 0.7), "microwave humming": (0.0, 0.6),
    "microwave beeping": (0.05, 0.9), "vacuum cleaner": (0.05, 0.95), "washing machine": (0.0, 0.7),
    "dishes clattering": (0.05, 0.7), "music playing": (0.0, 0.9), "the TV": (0.0, 0.9), "a film playing": (0.0, 0.85),
    "loud music and voices": (0.1, 0.8), "raised voices": (0.5, 0.75), "shouting and crashing": (0.85, 0.5),
    "sobbing": (0.45, 0.5), "a bin lid banging": (0.15, 0.5), "heavy breathing and thuds": (0.15, 0.3),
    "snoring": (0.0, 0.8), "breaking_glass": (0.8, 0.6), "smoke_alarm": (0.95, 0.95), "gunshot": (1.0, 0.4),
    "scream": (0.9, 0.6), "doorbell": (0.2, 0.95), "knocking": (0.25, 0.7), "footsteps": (0.2, 0.3),
    "a thud": (0.4, 0.2), "car crash": (0.95, 0.5),
}
VOLUME_ALARM = {"low": 0.0, "medium": 0.0, "high": 0.15, "loud": 0.35, "intense": 0.6}
_SWEAR = __import__("re").compile(r"\b(fuck\w*|shit\w*|damn\w*|hell|bastard|bitch\w*|crap|asshole|goddamn\w*)\b", 2)
_PAIN = __import__("re").compile(r"(\b(ow+|ouch|argh+|aagh+|aah+|help( me)?|it hurts|stop it|get off( me)?)\b|!{2,})", 2)


def sound_traits(sound, volume="medium"):
    """(alarm, identify) for a sound by name; unknown sounds: alarm from loudness, middling identify."""
    s = str(sound or "").strip().lower()
    a, i = SOUND_TRAITS.get(s, (None, None))
    if a is None:
        a, i = VOLUME_ALARM.get(volume, 0.0), 0.5
    return min(1.0, a + VOLUME_ALARM.get(volume, 0.0) * 0.5), i


def speech_alarm(speech):
    """How alarming a line is: yelling, swearing, cries of pain or for help."""
    if not speech:
        return 0.0
    text = str(speech.get("utterance") or "")
    a = {"high": 0.3, "loud": 0.5, "intense": 0.7}.get(speech.get("volume") or "medium", 0.0)
    if _SWEAR.search(text):
        a += 0.2
    if _PAIN.search(text) or speech.get("speech_act") in ("scream", "cry_out", "plead"):
        a += 0.45
    if text.isupper() and len(text) > 6:
        a += 0.15
    return round(min(1.0, a), 2)


# how loud each volume tier is, 0-1 (brain/perception.py VOLUME_TIERS, as a share of the loudest)
LEVEL = {"low": 0.15, "medium": 0.3, "high": 0.55, "loud": 0.75, "intense": 1.0}
MASKING = 0.8                     # how much a room as loud as the sound itself drowns it out
FOCUS_DULLS = 0.5                 # how much being fully absorbed costs (on top of the senses)


def _act_type(c):
    return (c.get("activity") or {}).get("type")


def profile(c):
    """{"focus", "hearing", "sight"} for what they're doing right now."""
    t = _act_type(c)
    if not t:
        return dict(DEFAULT_ATTENTION, focus=0.0)
    try:
        from systems.activities import ACTIVITIES
        own = (ACTIVITIES.get(t) or {}).get("attention")
    except Exception:                                     # noqa: BLE001
        own = None
    out = dict(DEFAULT_ATTENTION)
    out.update(ATTENTION.get(t) or {})
    out.update(own or {})
    return out


def sounds_for(act_type):
    try:
        from systems.activities import ACTIVITIES
        own = (ACTIVITIES.get(act_type) or {}).get("sounds")
        if own is not None:
            return own
    except Exception:                                     # noqa: BLE001
        pass
    return SOUNDS.get(act_type) or []


def _same_space(a, b):
    return a.get("building_id") == b.get("building_id") and (a.get("room_id") == b.get("room_id")
                                                             or not a.get("building_id"))


def _contribution(listener, x, y, volume, same_room):
    d = abs((listener.get("x") or 0) - (x or 0)) + abs((listener.get("y") or 0) - (y or 0))
    falloff = 1.0 / (1.0 + d / 4.0)
    return LEVEL.get(volume, LEVEL["medium"]) * falloff * (1.0 if same_room else 0.35)


def room_loudness(world, c, exclude=None):
    """0 silent .. 1 deafening: everything sounding around them, nearer and in the same room counting most.
    exclude: the id of the source being listened to (it doesn't drown itself out)."""
    quiet = 1.0
    for o in (world.get("characters") or {}).values():
        if o is c or o.get("id") == exclude or o.get("off_grid") or o.get("x") is None:
            continue
        same = _same_space(c, o)
        if not same and o.get("building_id") != c.get("building_id"):
            continue
        sp = o.get("current_speech")
        if sp and sp.get("utterance") and sp.get("medium") not in ("text", "email"):
            quiet *= 1 - _contribution(c, o["x"], o["y"], sp.get("volume") or "medium", same)
        snd = o.get("active_sound")
        if snd:
            quiet *= 1 - _contribution(c, o["x"], o["y"], snd.get("volume") or "medium", same)
    props = world.get("props") or []
    for p in (props.values() if isinstance(props, dict) else props):
        if p.get("id") == exclude or p.get("building_id") != c.get("building_id"):
            continue
        if p.get("active_sound"):
            quiet *= 1 - _contribution(c, p.get("x"), p.get("y"), p.get("active_sound_volume") or "medium", True)
    tick = world.get("tick", 0)
    for e in world.get("ambient_sounds") or []:
        if e.get("expires_at_tick", 0) >= tick:
            quiet *= 1 - _contribution(c, e.get("x"), e.get("y"), e.get("volume") or "medium", True)
    return round(1 - quiet, 3)


def adjust(c, world, clarity, volume="medium", source_id=None, alarm=0.0):
    """Clarity (0-1, from distance and walls) after what they're doing and the noise around them. Returns
    (clarity, why or None) -- why it was dulled, in words, when it was by much. An alarming sound (alarm 0-1: a
    scream, a crash, someone yelling and swearing) cuts through all three."""
    if clarity <= 0:
        return 0.0, None
    prof = profile(c)
    noise = room_loudness(world, c, exclude=source_id)
    signal = LEVEL.get(volume, LEVEL["medium"])
    masked = MASKING * max(0.0, min(1.0, noise / max(signal, 0.05)))
    through = 1 - max(0.0, min(1.0, alarm))
    from systems.meters import level                      # someone worried, worn out or absent-minded takes in less
    notices = 1 - UNFOCUSED_DULLS * (1 - level(c, "focus", world) / 100) * through
    out = (clarity * notices * (1 - prof["hearing"] * through) * (1 - FOCUS_DULLS * prof["focus"] * through)
           * (1 - min(0.95, masked) * (1 - 0.5 * alarm)))
    why = None
    if out < clarity * 0.6:
        parts = []
        if prof["hearing"] >= 0.3 or prof["focus"] >= 0.5:
            parts.append(f"busy with {str(_act_type(c)).replace('_', ' ')}")
        if masked >= 0.3:
            parts.append("the noise around them")
        why = " and ".join(parts) or None
    return round(max(0.0, out), 3), why


# ── worth thinking about ─────────────────────────────────────────────────────────────────────────────────────────────
# The user (2026-12-10): "a tag on statements that if heard, should cause a character to consider this, meaning that we
# ask AI to consider it". A line or sound carrying "consider": True (a TV news item, a loud crash) that someone actually
# hears clearly enough -- and isn't too absorbed to take in -- wakes their AI to think about it, once per item.

UNFOCUSED_DULLS = 0.3            # with no focus at all, this much less of what is heard gets through
CONSIDER_CLARITY = 0.35
CONSIDER_MAX_FOCUS = 0.65
ALARMING = 0.5                    # an alarming sound or line is always worth thinking about, if heard


def home_alone(c, world):
    """At home with no one else from the household there."""
    h = (world.get("households") or {}).get(c.get("household_id")) or {}
    home = h.get("building_id") or h.get("home_building_id")
    if not home or c.get("building_id") != home:
        return False
    chars = world.get("characters") or {}
    return not any(m != c.get("id") and (chars.get(m) or {}).get("building_id") == home
                   and not (chars.get(m) or {}).get("off_grid") for m in h.get("members", []))


def consider(c, world, key, line, clarity=1.0, alarm=0.0):
    """They heard something worth thinking about: wake their AI with it (once per key). Returns True if woken.
    Home alone, a strange or alarming noise says so -- it may need looking into."""
    if clarity < CONSIDER_CLARITY or profile(c)["focus"] * (1 - alarm) > CONSIDER_MAX_FOCUS:
        return False
    if alarm >= ALARMING and home_alone(c, world):
        line += " You're home alone -- and you weren't expecting anyone to be making noise."
    if (c.get("activity") or {}).get("type") in ("sleep", "nap", "take_nap"):
        return False
    seen = c.setdefault("_considered", [])
    if key in seen:
        return False
    seen.append(key)
    del seen[:-30]
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)
    try:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "heard_notable", {"line": line})
    except Exception:                                     # noqa: BLE001
        pass
    return True


# ── turning toward what they hear ─────────────────────────────────────────────────────────────────────────────────
# The user (2026-12-10): "sound or people talking ... will make a character face that character or sound in case they
# are either engaged in conversation or idle". perception picks the most noticeable thing heard and, for someone idle
# or talking, sets c["attend_to"] = {"x", "y", "until_tick", "source_id"?}; the frontend turns them toward it (the
# body when free to turn, the head when seated or busy).
ATTEND_TICKS = 8
FREE_TO_TURN = {"socialize", "speak", "hangout", "wait", "sit_and_relax", "daydream", "reflect"}


def free_to_attend(c):
    act = (c.get("activity") or {}).get("type")
    return not act or act in FREE_TO_TURN or act in ("watch_tv", "watch_movie")


def attend(c, world, heard):
    """From perception's heard events: turn toward the most noticeable (clarity x alarm, the person speaking to you
    first), if they're idle or in conversation and it has a place."""
    if not free_to_attend(c) or c.get("is_moving"):
        return None
    best, score = None, 0.0
    for e in heard:
        if e.get("clarity", 0) < 0.3 or not e.get("direction"):
            continue
        s = e.get("clarity", 0) * (0.5 + e.get("alarm", 0))
        if e.get("type") == "speech" and e.get("to_me"):
            s += 0.5
        if (c.get("activity") or {}).get("type") in ("watch_tv", "watch_movie") and e.get("alarm", 0) < ALARMING:
            continue                                          # only an alarming sound pulls them off the screen
        if s > score:
            best, score = e, s
    if not best:
        return None
    x, y = best.get("x"), best.get("y")
    if x is None and best.get("source_id"):
        o = (world.get("characters") or {}).get(best["source_id"]) or {}
        x, y = o.get("x"), o.get("y")
    if x is None:
        return None
    c["attend_to"] = {"x": x, "y": y, "until_tick": world.get("tick", 0) + ATTEND_TICKS,
                      **({"source_id": best["source_id"]} if best.get("source_id") else {})}
    return c["attend_to"]


# ── activity sounds ─────────────────────────────────────────────────────────────────────────────────────────────────

SWEEP_S = 2


def _step_sounds(c, world):
    act = c.get("activity") or {}
    key = (act.get("type"), act.get("phase"), act.get("started_tick") or act.get("phase_started_tick"))
    if c.get("_snd_key") == list(key) or c.get("_snd_key") == key:
        return
    c["_snd_key"] = list(key)
    c.pop("active_sound", None)
    if not act.get("type") or c.get("x") is None:
        return
    for s in sounds_for(act["type"]):
        if s.get("phase", "using") != act.get("phase"):
            continue
        if s.get("mode") == "sustained":
            c["active_sound"] = {"sound": s["sound"], "volume": s.get("volume", "medium"),
                                 **({"alarm": s["alarm"]} if "alarm" in s else {}),
                                 **({"identify": s["identify"]} if "identify" in s else {})}
        else:
            from brain.perception import emit_ambient_sound
            emit_ambient_sound(world, c["x"], c["y"], s["sound"], s.get("volume", "medium"))


def sweep(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        if c.get("off_grid") or c.get("is_workplace_npc"):
            c.pop("active_sound", None)
            continue
        try:
            _step_sounds(c, world)
        except Exception as exc:                          # noqa: BLE001
            print(f"[attention] sounds {c.get('id')}: {exc!r}")


scheduler.register_recurring("activity_sounds", sweep, SWEEP_S, 1)
