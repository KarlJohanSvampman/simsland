from systems.states import strain


def analyze_sms_tone(text):
    t = text.lower()

    if any(w in t for w in ["hate", "angry", "stupid", "idiot"]):
        return "negative"

    if any(w in t for w in ["love", "thanks", "great", "nice"]):
        return "positive"

    return "neutral"


def apply_sms_emotion(receiver, sender, text):

    tone = analyze_sms_tone(text)

    # a nasty text stings, a kind one eases things a little
    strain(receiver, {"negative": 3, "positive": -1}.get(tone, 0), None, {"negative": "nasty_text", "positive": "kind_text"}.get(tone))
