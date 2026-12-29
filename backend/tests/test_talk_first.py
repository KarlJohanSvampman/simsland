"""The rest of a conversation goes ahead of everything else waiting at the model but cuts nobody off. Run: python -m pytest -q tests/test_talk_first.py"""
import asyncio
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_order(monkeypatch):
    from llm import llm_gate as G, provider
    monkeypatch.setattr(provider, "settings", lambda name=None: {"max_concurrency": 1})
    order = []

    async def job(name, s):
        order.append("start " + name)
        await asyncio.sleep(s)
        order.append("end " + name)
        return name

    got = {}

    def ask(name, priority, s=0.2):
        got[name] = G.run_llm_call(job(name, s), priority=priority, profile="talk_first_test")
    ts = []
    for name, pr in (("diary", G.PRIORITY_BACKGROUND), ("summary", G.PRIORITY_BACKGROUND), ("talk", G.PRIORITY_TALK), ("urgent", G.PRIORITY_URGENT)):
        if name == "urgent":
            while "start talk" not in order:
                time.sleep(0.01)
        t = threading.Thread(target=ask, args=(name, pr))
        t.start()
        ts.append(t)
        time.sleep(0.03)
    for t in ts:
        t.join(5)
    assert [x for x in order if x.startswith("start")] == ["start diary", "start talk", "start urgent", "start summary"]
    assert all(got[n] == n for n in got), got
