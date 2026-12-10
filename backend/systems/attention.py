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
        if sp and sp.get("utterance"):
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


def adjust(c, world, clarity, volume="medium", source_id=None):
    """Clarity (0-1, from distance and walls) after what they're doing and the noise around them. Returns
    (clarity, why or None) -- why it was dulled, in words, when it was by much."""
    if clarity <= 0:
        return 0.0, None
    prof = profile(c)
    noise = room_loudness(world, c, exclude=source_id)
    signal = LEVEL.get(volume, LEVEL["medium"])
    masked = MASKING * max(0.0, min(1.0, noise / max(signal, 0.05)))
    out = clarity * (1 - prof["hearing"]) * (1 - FOCUS_DULLS * prof["focus"]) * (1 - min(0.95, masked))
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

CONSIDER_CLARITY = 0.35
CONSIDER_MAX_FOCUS = 0.65


def consider(c, world, key, line, clarity=1.0):
    """They heard something worth thinking about: wake their AI with it (once per key). Returns True if woken."""
    if clarity < CONSIDER_CLARITY or profile(c)["focus"] > CONSIDER_MAX_FOCUS:
        return False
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
            c["active_sound"] = {"sound": s["sound"], "volume": s.get("volume", "medium")}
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
