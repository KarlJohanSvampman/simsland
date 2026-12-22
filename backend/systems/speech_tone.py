"""Controlled tone metadata for spoken and directed messages."""

TONES = (
    "discomfort", "indifferent", "normal", "nervous", "tired", "sad",
    "panicked", "afraid", "angry", "aggressive", "intimidating",
    "threatening", "insulting", "sarcastic", "humiliating", "patronizing",
    "glad", "happy", "worried", "whispering", "yelling", "embarrassed",
    "shaking", "stressed", "playful", "erotic", "seductive", "enthusiastic",
    "supportive", "comforting", "demanding", "casual", "hurtful",
    "serious", "naive", "sensual", "mocking", "authoritarian", "confused",
    "sick",
)

_HOSTILE = {"insulting", "humiliating", "patronizing", "hurtful"}
_THREATENING = {"threatening", "intimidating"}


def normalize(tone):
    value = str(tone or "normal").strip().lower().replace("-", "_").replace(" ", "_")
    return value if value in TONES else "normal"


def effective_speech_act(utterance, speech_act, tone):
    """Require actual words and a hostile delivery for insult/threat effects."""
    act = str(speech_act or "speak").lower()
    tone = normalize(tone)
    if not str(utterance or "").strip():
        return "speak" if act in {"insult", "threat", "threaten"} else act
    if tone in _THREATENING:
        return "threaten"
    if tone in _HOSTILE:
        return "insult"
    if act in {"insult", "threat", "threaten"}:
        return "argue"
    return act


def perceived_tone(speaker, listener, tone, utterance):
    """Return the observable delivery; listener bias can be added later."""
    return normalize(tone) if str(utterance or "").strip() else "normal"
