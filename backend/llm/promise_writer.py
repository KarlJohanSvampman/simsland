"""
llm/promise_writer.py -- a new government's promises in the party's own words (systems/promises.py). Plain data in, plain data out.
"""

import re

from llm.llm_gate import PRIORITY_BACKGROUND
from llm.topic_reader import _ask


def write(d):
    """{area: {"title", "hope"}}; None: no answer."""
    raw = _ask("You write the promises of a made-up political party in a life simulation. Concrete, everyday things people would notice, no numbers you can't know. Only the lines asked for.",
               f"The {d['party']} has just won the election. It stands for: {d['stands_for']}\n\nIt will make one promise for each of these areas:\n"
               + "\n".join(f"{k}: {v}" for k, v in d["areas"].items())
               + "\n\nFor each area one line:\narea | the promise in at most 8 words | what they hope to have achieved when their term is over, one short sentence",
               tokens=90 + 60 * len(d["areas"]), priority=PRIORITY_BACKGROUND)
    return parse(raw, d["areas"]) if raw else None


def parse(raw, areas):
    out = {}
    for line in str(raw).splitlines():
        f = [x.strip(" *\"-") for x in line.split("|")]
        if len(f) < 3:
            continue
        said = re.sub(r"[^a-z]+", "_", f[0].lower()).strip("_")
        k = next((a for a in areas if a == said or a in said), None)
        if k and f[1] and k not in out:
            out[k] = {"title": " ".join(f[1].split()[:12])[:90], "hope": f[2][:220]}
    return out or None
