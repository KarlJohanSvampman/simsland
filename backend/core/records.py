"""core/records.py -- a world-level record with fields of its own, made whole whenever it is reached: it may be missing (a new
world) or have been emptied (api/admin.py::reset_characters)."""

import copy


def record(world, key, **fields):
    st = world.setdefault(key, {})
    for k, v in fields.items():
        if k not in st:
            st[k] = copy.deepcopy(v)
    return st
