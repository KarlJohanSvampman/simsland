"""
systems/build_up.py -- how something somebody feels or does comes about, without dice.

The user (2026-12-28): "lets remove anything thats randomly going to change state of mind, or behavior ... all behavior will be driven by states
of mind and body and daily and weekly needs and emotional responses to things and people and behavior perceived ... all the things that are in
some sense random in real life from one individual's perspective, meaning that you have little control, those are the only things that should be
randomized".

Dice stay for illness, accidents, luck, how well something succeeds, the town, and people who aren't characters. For the rest:

    builds(c, key, by)       it adds up. Each time there is reason for it (a day of strain, a request, a fight) `by` is added, more the more
                             reason there is; at 1 it happens and what is over is kept. No reason (by <= 0): it ebbs away.
                             c["_building"] = {key: 0-1}
    leans(p)                 a choice made once: they do what they are more inclined to
    pick(options, weights)   the one there is most reason for
    taste(c, key, options)   nothing to choose by but what they happen to like: always the same for the same person
"""

import hashlib

KEPT = 80


def builds(c, key, by):
    d = c.get("_building")
    if not isinstance(d, dict):
        d = c["_building"] = {}
    at = d.get(key, 0.0)
    if by <= 0:
        if at:
            d[key] = round(at / 2, 4)
            if d[key] < 0.01:
                del d[key]
        return False
    at += by
    if at < 1 - 1e-6:
        d.pop(key, None)                                  # the latest last: what hasn't come up for long goes first
        d[key] = round(at, 5)
        for k in list(d)[:-KEPT]:
            del d[k]
        return False
    d[key] = round(min(at - 1, 0.99), 5)
    return True


def leans(p):
    return p >= 0.5


def pick(options, weights):
    options, weights = list(options), list(weights)
    return max(zip(weights, range(0, -len(options), -1), options))[2] if options else None


def taste(c, key, options):
    options = list(options)
    if not options:
        return None
    n = int(hashlib.md5(f"{(c or {}).get('id')}:{key}".encode()).hexdigest()[:8], 16)
    return options[n % len(options)]
