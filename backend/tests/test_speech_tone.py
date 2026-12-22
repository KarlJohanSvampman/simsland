"""Tone is explicit speech metadata; hostile effects require words and tone."""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems.speech_tone import TONES, effective_speech_act, normalize

assert "serious" in TONES
assert "naive" in TONES
assert "sensual" in TONES
assert "mocking" in TONES
assert "authoritarian" in TONES
assert "confused" in TONES
assert "sick" in TONES
assert normalize("not-a-tone") == "normal"
assert effective_speech_act("You will regret this.", "declare", "threatening") == "threaten"
assert effective_speech_act("You will regret this.", "declare", "normal") == "declare"
assert effective_speech_act("You are pathetic.", "insult", "normal") == "argue"
assert effective_speech_act("You are pathetic.", "declare", "insulting") == "insult"
print("all passed")
