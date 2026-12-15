"""One message store per character, every kind, in and out (the user, 2026-12-15). Run: python -m pytest -q tests/test_message_store.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.inbox as I                                    # noqa: E402


def _w():
    m = {"id": "m", "name": "Margaret Moore", "inbox": []}
    r = {"id": "r", "name": "Rebecca Carter", "inbox": []}
    return {"tick": 100, "characters": {"m": m, "r": r}}, m, r


def test_text_lines_on_both_stores():
    w, m, r = _w()
    conv = {"id": "c1", "medium": "text", "participants": ["m", "r"]}
    I.on_line(w, conv, "m", 100, "Hey, you walked off")
    I.on_line(w, conv, "r", 160, "Sorry!")
    assert [(e["kind"], e["dir"], e["body"]) for e in m["inbox"]] == [("text", "out", "Hey, you walked off"), ("text", "in", "Sorry!")]
    assert m["inbox"][0]["read"] and not m["inbox"][1]["read"]
    assert I.unread_count(m["inbox"]) == 1                       # outgoing never counts as unread


def test_a_call_once_each_side():
    w, m, r = _w()
    conv = {"id": "c2", "medium": "call", "participants": ["m", "r"]}
    for t in (200, 210, 220):
        I.on_line(w, conv, "r" if t == 210 else "m", t, "...")
    assert [(e["kind"], e["dir"]) for e in m["inbox"]] == [("call", "out")]
    assert [(e["kind"], e["dir"]) for e in r["inbox"]] == [("call", "in")]


def test_phone_log_newest_first_with_older_records():
    w, m, r = _w()
    I.record(w, m, "voicemail", "out", "r", "call me", 300, note="no answer")
    I.record(w, m, "email", "in", "r", "re: garden", 250)
    m["screen_log"] = [{"action": "phone_send_text", "with": "r", "since_tick": 50}]
    log = I.entries(m, w)
    assert [(e["kind"], e["dir"], e["tick"]) for e in log] == [("voicemail", "out", 300), ("email", "in", 250), ("text", "out", 50)]
    assert log[-1]["with_name"] == "Rebecca Carter"
