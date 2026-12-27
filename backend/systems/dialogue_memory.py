"""
systems/dialogue_memory.py

Per the user's explicit ask: every spoken exchange -- what a character
says AND what they hear -- gets committed to real memory (store_memory),
tagged with lightweight keywords extracted from the utterance so a later
recall/search can actually surface "that conversation about X" instead of
only ever matching a memory's exact original wording.

No NLP library involved -- a plain stopword-filtered token list, same
spirit as this codebase's existing keyword-bucket approach (see
llm_brain.py's speech-cue regex, stories.py's CATEGORY_KEYWORDS).
Deliberately low importance (0.2) -- store_memory()'s importance/recency-
scored 150-cap (brain/memory.py::prune_memories) then naturally lets
these fade out first once the cap fills, rather than crowding out a
character's genuinely notable memories with routine chatter.
"""

from systems.states import mind
import re

_STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "then", "so", "of", "to", "in", "on",
    "at", "for", "with", "as", "is", "are", "was", "were", "be", "been", "being",
    "i", "you", "he", "she", "it", "we", "they", "me", "him", "her", "us", "them",
    "my", "your", "his", "its", "our", "their", "this", "that", "these", "those",
    "do", "does", "did", "have", "has", "had", "will", "would", "can", "could",
    "should", "not", "no", "yes", "just", "really", "very", "about", "up", "out",
    "get", "got", "going", "go", "think", "know", "like", "well", "okay", "ok",
    "there", "here", "what", "when", "where", "who", "why", "how", "some", "any",
}

_WORD_RE = re.compile(r"[A-Za-z']+")


def extract_keywords(text, limit=5):
    """Cheap, deterministic keyword pull: real (non-stopword) tokens,
    with a mid-sentence capitalized word (very likely a name/proper noun
    -- the most useful thing to later search by) prioritized first, then
    other content words, capped at `limit`."""
    if not text:
        return []
    words = _WORD_RE.findall(text)
    seen = set()
    proper, other = [], []
    for i, w in enumerate(words):
        lw = w.lower()
        if lw in _STOPWORDS or len(lw) < 3 or lw in seen:
            continue
        seen.add(lw)
        if w[0].isupper() and i > 0:
            proper.append(lw)
        else:
            other.append(lw)
    return (proper + other)[:limit]


MAX_QUOTES = 3                     # exact lines kept on one conversation's memory


def remember_dialogue(speaker, listener, utterance, world, speech_act=None, conversation_type=None, conv=None):
    """What was said, kept on the ONE memory each person has of the conversation (brain/conversations.py writes it at
    their first line; systems/conversation_archive.py rewrites it with the subject once the AI has read the talk).

    The user (2026-12-10): "I don't think we need to log every line said as an event ... there should never be more
    than one event relating to the same conversation." Before, every line wrote two more memories ("Patrick told you
    something about sure, yeah", "You told Patrick something about patrick"), a dozen a minute.

    Now a routine line adds only its keywords to that memory's tags (so "that talk about X" can still be recalled). A
    salient line -- a threat, an argument, someone clearly upset -- adds its exact words to it (the last MAX_QUOTES).
    Someone who only listened gets their one memory of the conversation here, the first time a line reaches them."""
    from systems.memory_detail import compute_salience

    keywords = extract_keywords(utterance)
    high_salience = compute_salience(conversation_type=conversation_type, emotion=mind(speaker),
                                     other_emotion=mind(listener) if listener else None)
    for who, other, said in ((speaker, listener, True), (listener, speaker, False)):
        if not who or not other:
            continue
        m = _conversation_memory(who, other, world, conv)
        if m is None:
            continue
        tags = m.setdefault("tags", [])
        for k in keywords:
            if k not in tags:
                tags.append(k)
        if high_salience and utterance:
            quote = f'I said: "{utterance}"' if said else f'{other.get("name", "They")} said: "{utterance}"'
            quotes = m.setdefault("quotes", [])
            quotes.append(quote)
            del quotes[:-MAX_QUOTES]
            render(m)
            m["importance"] = max(float(m.get("importance") or 0), 0.4)
            m["aggregate"] = False                        # kept word for word, not blurred into the hourly summary


def render(m, base=None):
    """The memory's text = what the conversation was (its base) + the lines worth keeping word for word."""
    if base is not None:
        m["base_text"] = base
    m.setdefault("base_text", m.get("text") or "")
    m["text"] = " ".join([m["base_text"]] + list(m.get("quotes") or []))


def _conversation_memory(c, other, world, conv):
    """c's memory of this conversation: the one with its conv_id; written now for someone who hasn't spoken yet."""
    if not conv or not conv.get("id"):
        return None
    for m in reversed(c.get("memories") or []):
        if m.get("conv_id") == conv["id"]:
            return m
    written = conv.setdefault("_mem_written", [])
    if c.get("id") in written:
        return None                                       # written and since pruned: nothing to add to
    written.append(c["id"])
    from brain.memory import store_memory
    names = [((world.get("characters") or {}).get(p) or {}).get("name") or "someone"
             for p in conv.get("participants") or [] if p != c.get("id")]
    medium = " on the phone" if conv.get("medium") in ("phone", "call") else ""
    store_memory(c, f"Talked with {' and '.join(names) or other.get('name', 'someone')}{medium}.",
                 importance=0.3, tags=["conversation"], kind="conversation", tick=world.get("tick", 0),
                 people=[p for p in conv.get("participants") or [] if p != c.get("id")], conv_id=conv["id"],
                 source="conversation")
    for m in reversed(c.get("memories") or []):
        if m.get("conv_id") == conv["id"]:
            return m
    return None
