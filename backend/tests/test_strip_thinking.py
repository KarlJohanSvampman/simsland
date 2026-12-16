"""A "thinking" model's reasoning never reaches the parser (2026-12-16)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from llm.provider import strip_thinking, reply_text

assert strip_thinking('<think>should I wait? {"x":1}</think>\n{"action": "wait"}') == '{"action": "wait"}'
assert strip_thinking('<THINKING>a</THINKING>{"a":1}') == '{"a":1}'
assert strip_thinking('reasoning without its opener</think>{"a":2}') == '{"a":2}'
assert strip_thinking("<think>cut off while thinking") == ""
assert strip_thinking("I think so.") == "I think so."
assert strip_thinking('{"thought": "I think we should go"}') == '{"thought": "I think we should go"}'
# both response shapes
assert reply_text({"choices": [{"message": {"content": "<think>x</think>hi"}}]}) == "hi"
assert reply_text({"message": {"content": "<think>x</think>hi"}}) == "hi"
assert reply_text({"choices": [{"message": {"content": [{"type": "reasoning", "text": "x"}, {"type": "text", "text": "hi"}]}}]}) == "hi"
print("all passed")
