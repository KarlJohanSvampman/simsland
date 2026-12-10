"""
systems/voice.py

How a character talks, rolled once and kept: how much they say, how casual, how direct, how warm, what kind of humour,
and one verbal habit. Goes into every prompt (brain/context_builder.py::_sec_identity) together with the lines they
said lately, which they are told not to reuse.

Why (live, 2026-11-23): across 419 distinct conversation lines "what's going on" came up 66 times, "we need to talk"
and "I think we need to" were everywhere, and most lines opened with the listener's name and "I understand" / "calm
down". Everyone spoke as the same calm counsellor. The prompt gave the model nothing to tell voices apart: traits went
in as raw ids ("cognition_selfaware, power_gatekeeper") and only 15% of characters had a speech_style.

c["voice"] = {"length": i, "register": i, "directness": i, "warmth": i, "humor": i, "habit": "...",
              "vocabulary": "Moderate Adult", "talkativeness": i, "profanity": "little",
              "intelligibility": 0.0-1.0, "catchphrases": ["..."]}
and c["speech_style"] (speech_style_registry: one for everyone; "plain_spoken" is the no-quirk one).

The user (2026-12-10) asked for the rest:
  vocabulary      -- a level (VOCABULARY): how many words a line runs to, basic or advanced words, how correct the grammar
                     is; the elder levels use old-school words. From age, education and traits.
  talkativeness   -- 0..4 (TALKATIVENESS): fewer words than it takes to get the meaning across .. far more than it takes.
  catchphrases    -- words and phrases they overuse; a list anyone can add to (c["voice"]["catchphrases"]).
  profanity       -- none | little | moderate | excessive.
  intelligibility -- how easy they are to understand when they talk: the style, the vocabulary, the traits. Low means
                     people mishear and misunderstand them more (systems/misunderstanding.py).
  authority       -- 0..1: how much their voice commands. With someone upset, angry or not listening, enough of it
                     (plus being their parent or boss) calms them, gets them to listen or to accept; too little, against
                     someone defiant, starts a fight instead (authority_effect, in the conversation writer's brief).
Anything missing on a saved voice is filled in without re-rolling the rest.
Rolled lazily the first time a prompt needs it, so a running sim gets voices without a reset. The roll is seeded by
the character id, so it comes out the same if it ever has to be rolled again, and leans on the character's traits.
"""

import random

AXES = {
    "length": [
        "you say a few words at a time and rarely finish a full sentence",
        "short, plain sentences",
        "a sentence or two, no more",
        "you go on -- long sentences, asides, explaining yourself",
    ],
    "register": [
        "casual and loose",
        "plain everyday words",
        "careful, proper wording",
        "lots of slang",
    ],
    "directness": [
        "blunt -- the point comes first",
        "straight, but polite about it",
        "roundabout -- you hint before you get to it",
        "guarded -- you give little away",
    ],
    "warmth": [
        "warm and affectionate",
        "friendly enough",
        "cool and matter-of-fact",
        "prickly, quick to snap",
    ],
    "humor": [
        "serious, little humour",
        "dry humour",
        "goofy",
        "teasing",
    ],
}

BASE_WEIGHTS = {
    "length": [2, 4, 4, 2],
    "register": [4, 4, 2, 1],
    "directness": [3, 4, 2, 2],
    "warmth": [3, 4, 3, 1],
    "humor": [4, 3, 1, 2],
}

# trait -> {axis: option index it pushes toward}
TRAIT_LEAN = {
    "aggressive": {"warmth": 3, "directness": 0},
    "controlling": {"directness": 0},
    "cynical": {"humor": 1, "warmth": 2},
    "cheerful": {"warmth": 0, "humor": 2},
    "tactful": {"directness": 1},
    "polite": {"register": 2, "directness": 1},
    "charismatic": {"length": 3, "humor": 3},
    "dishonest": {"directness": 2},
    "shy": {"length": 0, "directness": 3},
    "introverted": {"length": 1, "directness": 3},
    "extroverted": {"length": 3, "warmth": 0},
    "disciplined": {"length": 1},
    "grumpy": {"warmth": 3, "humor": 1},
    "kind": {"warmth": 0},
    "playful": {"humor": 2},
    "sarcastic": {"humor": 1},
    "anxious": {"directness": 2},
    "confident": {"directness": 0},
    "power_gatekeeper": {"warmth": 2, "directness": 3},
    "cognition_logical": {"register": 2},
}

# speech_style_registry ids that already say how long/direct they are
STYLE_LEAN = {
    "terse_clipped": {"length": 0},
    "verbose_rambler": {"length": 3},
    "folksy_slang": {"register": 3},
    "formal_archaic": {"register": 2},
    "blunt_no_filter": {"directness": 0},
    "overly_polite": {"directness": 2, "warmth": 0},
    "sarcastic_deadpan": {"humor": 1},
}

HABITS = [
    "you start a lot of sentences with \"Look,\" or \"Okay so\"",
    "you answer questions with a question",
    "you hardly ever use people's names",
    "you trail off with \"...\" when unsure",
    "you say \"honestly\" or \"to be fair\" a lot",
    "you change the subject to something you care about",
    "you exaggerate (\"a million times\", \"the worst ever\")",
    "you use pet names (\"hon\", \"buddy\", \"pal\")",
    "you mutter half your thoughts out loud",
    "you make little jokes when things get tense",
    "you complain a bit before agreeing to anything",
    "you get to the practical part fast: who, what, when",
    "you mention food, money or the weather out of nowhere",
    "you repeat the other person's last word back as a question",
    "you swear mildly when annoyed",
    "you bring up something from the past (\"like that time...\")",
]

CHILD_HABITS = [
    "you ask \"why?\" a lot",
    "you mix up words a little",
    "you get excited and talk fast, lots of \"and then\"",
    "you go quiet and give one-word answers when upset",
    "you tell on people (\"Mom, he...\")",
    "you bring up toys, games or snacks out of nowhere",
    "you exaggerate (\"a million times\", \"forever\")",
    "you whine a bit when you don't get your way",
]

# ── vocabulary, talkativeness, profanity, catchphrases, how easy to understand ──────────────────────────────────────

VOCABULARY = {
    "Basic Child":           {"words": "3 to 8", "words_kind": "simple everyday words, a few mixed up", "grammar": 70},
    "Basic Adolescent":      {"words": "4 to 12", "words_kind": "everyday words and teen slang", "grammar": 85},
    "Articulate Adolescent": {"words": "8 to 18", "words_kind": "a good range, the odd big word tried out", "grammar": 95},
    "Basic Adult":           {"words": "5 to 12", "words_kind": "simple, common words", "grammar": 85},
    "Moderate Adult":        {"words": "8 to 16", "words_kind": "everyday words with some richer ones", "grammar": 92},
    "Advanced Adult":        {"words": "10 to 22", "words_kind": "precise, varied words", "grammar": 97},
    "University Level":      {"words": "12 to 25", "words_kind": "precise words and some specialist terms", "grammar": 98},
    "Academic Level":        {"words": "15 to 30", "words_kind": "abstract, technical, qualified wording", "grammar": 99},
    "Basic Elder":           {"words": "5 to 12", "words_kind": "plain, old-fashioned words", "grammar": 85},
    "Moderate Elder":        {"words": "8 to 16", "words_kind": "old-school words and expressions", "grammar": 92},
    "Advanced Elder":        {"words": "10 to 22", "words_kind": "refined, old-fashioned vocabulary", "grammar": 97},
}
VOCAB_RANK = {k: i for i, k in enumerate(["Basic Child", "Basic Adolescent", "Basic Adult", "Basic Elder",
                                          "Moderate Adult", "Moderate Elder", "Articulate Adolescent", "Advanced Adult",
                                          "Advanced Elder", "University Level", "Academic Level"])}
VOCAB_TIER = {"Basic Child": 0, "Basic Adolescent": 1, "Basic Adult": 1, "Basic Elder": 1, "Moderate Adult": 2,
              "Moderate Elder": 2, "Articulate Adolescent": 2, "Advanced Adult": 3, "Advanced Elder": 3,
              "University Level": 4, "Academic Level": 5}

TALKATIVENESS = [
    "says less than it takes -- people have to fill in the gaps",
    "economical: just enough words to get it across",
    "says about what it takes",
    "chatty: more words than it takes, extra detail and asides",
    "can't stop: far more words than it takes, circles back, over-explains",
]
PROFANITY = {
    "none": "never swears",
    "little": "swears only rarely, when really upset",
    "moderate": "swears now and then, more when annoyed",
    "excessive": "swears a lot, as punctuation",
}
CATCHPHRASE_POOL = ["basically", "literally", "to be honest", "at the end of the day", "you know what I mean",
                    "for real", "no way", "I mean", "anyway", "right?", "whatever", "fair enough", "oh boy",
                    "you bet", "goodness", "for heaven's sake", "like", "totally", "seriously", "no worries"]
ELDER_CATCHPHRASES = ["goodness gracious", "in my day", "mark my words", "dear me", "back in the day", "well I never"]
CHILD_CATCHPHRASES = ["awesome", "so cool", "not fair", "whatever", "duh", "for real"]

# how much each style helps or hurts being understood
STYLE_CLARITY = {"formal": 0.1, "pragmatic_instructive": 0.1, "robotic": 0.05, "terse_clipped": -0.05,
                 "technical_jargon": -0.1, "streetslang": -0.15, "immigrant": -0.2, "countryside": -0.1,
                 "disorganized": -0.25, "filler_heavy": -0.1, "malapropism_prone": -0.15, "childlike_adult": -0.05,
                 "verbose_rambler": -0.1, "folksy_slang": -0.1, "old_timey_sayings": -0.05}
STYLE_WEIGHTS = {"plain_spoken": 12}                       # most people have no particular quirk
EDU_VOCAB = {0: "Basic Adult", 1: "Basic Adult", 2: "Moderate Adult", 3: "Moderate Adult", 4: "Advanced Adult",
             5: "University Level", 6: "Academic Level"}


def _age(c):
    a = c.get("age")
    return a if isinstance(a, (int, float)) else 35


def roll_vocabulary(c, rng):
    age = _age(c)
    traits = {str(t).lower() for t in (c.get("traits") or [])}
    smart = bool(traits & {"intelligent", "genius", "bookworm", "cognition_logical", "curious", "articulate"})
    if age < 13:
        return "Basic Child"
    if age < 18:
        return "Articulate Adolescent" if smart or rng.random() < 0.25 else "Basic Adolescent"
    try:
        from systems.job_complexity import DEGREE_RANK
        rank = DEGREE_RANK.get(c.get("education") or "none", 0)
    except Exception:                                     # noqa: BLE001
        rank = 1
    if smart:
        rank += 1
    if age >= 65:
        return "Advanced Elder" if rank >= 4 else ("Moderate Elder" if rank >= 2 or rng.random() < 0.4 else "Basic Elder")
    return EDU_VOCAB.get(min(6, rank), "Moderate Adult")


def roll_extras(c, rng, world=None):
    traits = {str(t).lower() for t in (c.get("traits") or [])}
    style = c.get("speech_style")
    talk = [1, 3, 5, 3, 1]
    if traits & {"shy", "introverted", "reserved", "quiet"}:
        talk[0] += 4; talk[1] += 3
    if traits & {"extroverted", "talkative", "charismatic", "chatty"}:
        talk[3] += 4; talk[4] += 3
    if style == "verbose_rambler":
        talk[4] += 8
    if style in ("terse_clipped", "robotic", "intimidating"):
        talk[0] += 3; talk[1] += 5
    prof = {"none": 4, "little": 5, "moderate": 3, "excessive": 1}
    if _is_child(c):
        prof = {"none": 9, "little": 2, "moderate": 0, "excessive": 0}
    if traits & {"aggressive", "rude", "crude", "hot_tempered", "rebellious"} or style == "streetslang":
        prof["moderate"] += 4; prof["excessive"] += 3
    if traits & {"religious", "devout", "polite", "proper"} or style in ("formal", "overly_polite"):
        prof["none"] += 6
    if _age(c) >= 65:
        prof["none"] += 3
    pool = ELDER_CATCHPHRASES + CATCHPHRASE_POOL[:6] if _age(c) >= 65 else (
        CHILD_CATCHPHRASES if _age(c) < 16 else CATCHPHRASE_POOL)
    catch = rng.sample(pool, k=rng.choice([0, 1, 1, 2])) if pool else []
    auth = 0.45 + rng.uniform(-0.1, 0.1)
    auth += 0.15 * len(traits & {"confident", "assertive", "leader", "charismatic", "controlling", "dominant", "stern"})
    auth -= 0.15 * len(traits & {"shy", "timid", "anxious", "insecure", "meek", "submissive", "nervous"})
    auth += {"intimidating": 0.25, "formal": 0.1, "pragmatic_instructive": 0.1, "robotic": 0.05,
             "childlike_adult": -0.2, "disorganized": -0.15, "overly_polite": -0.1, "filler_heavy": -0.1}.get(style, 0.0)
    if _age(c) < 13:
        auth -= 0.25
    elif _age(c) >= 40:
        auth += 0.05
    return {"authority": round(max(0.05, min(0.95, auth)), 2),
            "talkativeness": _weighted(rng, talk),
            "profanity": list(prof)[_weighted(rng, list(prof.values()))],
            "catchphrases": catch}


def intelligibility(c, world=None):
    """0..1: how easy they are to understand -- their style, vocabulary and a few traits (and a little luck)."""
    v = c.get("voice") or {}
    s = 0.75 + STYLE_CLARITY.get(c.get("speech_style") or "", 0.0)
    s -= {"Basic Child": 0.15, "Academic Level": 0.05}.get(v.get("vocabulary"), 0.0)
    traits = {str(t).lower() for t in (c.get("traits") or [])}
    if traits & {"shy", "anxious", "nervous"}:
        s -= 0.05                                          # mumbles
    if traits & {"confident", "charismatic", "articulate"}:
        s += 0.05
    if (v.get("talkativeness") or 2) >= 4:
        s -= 0.05
    return round(max(0.2, min(0.98, s + (v.get("_clarity_luck") or 0.0))), 2)


def ensure_style(c, world=None, rng=None):
    """Everyone has a speech style now; most draw plain_spoken."""
    if c.get("speech_style"):
        return c["speech_style"]
    rng = rng or random.Random(f"style:{c.get('id') or c.get('name')}")
    pool = list((((world or {}).get("definitions") or {}).get("speech_style_registry") or {}).keys())
    if not pool:
        return None
    adults_only = {"childlike_adult", "intimidating", "formal_archaic", "technical_jargon", "old_timey_sayings"}
    if _is_child(c):
        pool = [p for p in pool if p not in adults_only and p not in ("immigrant", "robotic", "formal")]
    weights = [STYLE_WEIGHTS.get(p, 1) for p in pool]
    c["speech_style"] = pool[_weighted(rng, weights)]
    return c["speech_style"]


DEFIANT = {"rebellious", "stubborn", "proud", "impatient", "hot_tempered", "short_tempered", "defiant", "aggressive",
           "arrogant", "irritable"}


def _upset(c):
    t = float(c.get("emotional_temperature") or 0)
    if t >= 60 or float(c.get("stress") or 0) >= 70:
        return "upset"
    try:
        from systems.attention import profile
        if profile(c)["focus"] >= 0.5:
            return "not listening"
    except Exception:                                     # noqa: BLE001
        pass
    return None


def authority_effect(speaker, listener, world):
    """A line for the conversation writer when it matters: listener upset / angry / not listening, and the speaker's
    authority (with being their parent or boss) either enough to settle them, or too little against someone defiant --
    in which case pushing starts a fight. None otherwise."""
    state = _upset(listener)
    if not state:
        return None
    a = float(ensure(speaker, world).get("authority") or 0.45)
    try:
        from systems.family_roles import in_charge_of
        if in_charge_of(world, speaker, listener):
            a += 0.25
    except Exception:                                     # noqa: BLE001
        if _age(listener) < 16 <= _age(speaker):
            a += 0.2
    if listener.get("company_id") and speaker.get("id") == (((world.get("companies") or {}).get(
            listener.get("company_id")) or {}).get("boss_id")):
        a += 0.25
    traits = {str(t).lower() for t in (listener.get("traits") or [])}
    resist = 0.15 * len(traits & DEFIANT) + (0.15 if 13 <= _age(listener) < 18 else 0.0)
    resist += 0.1 if state == "upset" and float(listener.get("emotional_temperature") or 0) >= 80 else 0.0
    net = a - resist
    sf, lf = _first_name(speaker), _first_name(listener)
    if net >= 0.6:
        return (f"{lf} is {state}, but {sf}'s voice carries authority: when {sf} is firm, {lf} calms down, listens, "
                f"and goes along with it -- grudgingly, maybe.")
    if net <= 0.3:
        return (f"{lf} is {state}, and {sf} hasn't the authority to settle them: if {sf} pushes or lays down the law, "
                f"{lf} pushes back and it turns into an argument.")
    return None


def _first_name(c):
    return str(c.get("first_name") or c.get("name") or "they").split(" ")[0]


# lines nobody should reach for by default
STOCK_PHRASES = ("what's going on", "we need to talk", "I understand", "calm down",
                 "let's take a step back", "I'm here for you", "I appreciate")


def _weighted(rng, weights):
    total = sum(weights)
    r = rng.random() * total
    for i, w in enumerate(weights):
        r -= w
        if r <= 0:
            return i
    return len(weights) - 1


def _is_child(c):
    age = c.get("age")
    return (age is not None and age < 13) or c.get("age_group") in ("baby", "toddler", "child")


def roll(c):
    """A fresh voice for c, seeded by its id and leaning on its traits and speech_style."""
    rng = random.Random(f"voice:{c.get('id') or c.get('name')}")
    leans = {}
    for t in list(c.get("traits") or []) + list(c.get("personality_traits") or []):
        for axis, idx in TRAIT_LEAN.get(t, {}).items():
            leans.setdefault(axis, []).append(idx)
    for axis, idx in STYLE_LEAN.get(c.get("speech_style") or "", {}).items():
        leans.setdefault(axis, []).extend([idx, idx])          # the style is explicit, it counts double
    voice = {}
    for axis, base in BASE_WEIGHTS.items():
        w = list(base)
        for idx in leans.get(axis, []):
            w[idx] += 5
        if _is_child(c) and axis == "register":
            w[2] = 0                                           # no child talks in careful, proper wording
        voice[axis] = _weighted(rng, w)
    voice["habit"] = rng.choice(CHILD_HABITS if _is_child(c) else HABITS)
    return voice


def ensure(c, world=None):
    v = c.get("voice")
    if not isinstance(v, dict) or not all(isinstance(v.get(a), int) for a in AXES):
        v = roll(c)
        c["voice"] = v
    if world is not None:
        ensure_style(c, world)
    if "vocabulary" not in v or "talkativeness" not in v:      # added 2026-12-10: fill in, keep the rest
        rng = random.Random(f"voice2:{c.get('id') or c.get('name')}")
        v.setdefault("vocabulary", roll_vocabulary(c, rng))
        for k, val in roll_extras(c, rng, world).items():
            v.setdefault(k, val)
        v.setdefault("_clarity_luck", round(rng.uniform(-0.08, 0.08), 3))
    if "intelligibility" not in v and world is not None:
        v["intelligibility"] = intelligibility(c, world)
    return v


def describe(c, world=None):
    v = ensure(c, world)
    parts = []
    for axis, options in AXES.items():
        i = v.get(axis)
        if isinstance(i, int) and 0 <= i < len(options):
            parts.append(options[i])
    line = "How you talk: " + "; ".join(parts) + "."
    voc = VOCABULARY.get(v.get("vocabulary"))
    if voc:
        line += (f" Vocabulary ({v['vocabulary']}): {voc['words']} words a line, {voc['words_kind']}, grammar right "
                 f"about {voc['grammar']}% of the time.")
    t = v.get("talkativeness")
    if isinstance(t, int) and 0 <= t < len(TALKATIVENESS):
        line += f" Talkativeness: {TALKATIVENESS[t]}."
    if v.get("profanity") in PROFANITY:
        line += f" Swearing: {PROFANITY[v['profanity']]}."
    a = v.get("authority")
    if isinstance(a, (int, float)):
        line += " " + ("Your voice commands attention: people tend to listen when you put your foot down." if a >= 0.7
                       else "Your voice carries little authority: people talk over you or brush you off." if a <= 0.3
                       else "Your voice carries an ordinary amount of authority.")
    style = (((world or {}).get("definitions") or {}).get("speech_style_registry") or {}).get(c.get("speech_style"))
    if style and c.get("speech_style") != "plain_spoken":
        line += f" Style -- {style.get('name')}: {style.get('description')}"
    if v.get("catchphrases"):
        line += " Words you overuse: " + ", ".join(f'"{p}"' for p in v["catchphrases"]) + "."
    if v.get("habit"):
        # "now and then": told plainly, llama put the habit in every line (Anthony answering everything with one word
        # thrown back as a question -- "Thinking?", "Mistakes?", "Pressing?" -- live 2026-11-23)
        line += f" A habit that shows now and then, not in every line: {v['habit']}."
    return line


def recent_lines(c, n=5):
    """The last few distinct things c said, newest last (c["speech_log"], systems/speech_repeat.py)."""
    out = []
    for e in reversed(c.get("speech_log") or []):
        t = (e.get("utterance") or "").strip()
        if t and t.lower() not in (x.lower() for x in out):
            out.append(t if len(t) <= 140 else t[:137] + "...")
        if len(out) >= n:
            break
    return list(reversed(out))


def prompt_lines(c, world=None):
    lines = [describe(c, world)]
    said = recent_lines(c)
    if said:
        lines.append("Things you said lately -- don't reuse these words or openings, say something new in your own way: "
                     + " / ".join(f'"{s}"' for s in said))
    return lines
