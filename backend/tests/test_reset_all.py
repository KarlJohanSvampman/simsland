"""Starting over: a backup first, and nothing left that points at the people who are gone (api/admin.py::reset_characters).
Run: python -m pytest -q tests/test_reset_all.py"""
import gzip
import json
import os
import sys
import types
from contextlib import nullcontext

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

sys.modules["db"] = types.SimpleNamespace(load_world=None, save_world=None, world_lock=None, reads_world=lambda f: f)      # no database here

from house_world import make_world                             # noqa: E402
from api import admin                                          # noqa: E402
import core.definitions as defs                                # noqa: E402


@pytest.fixture
def world(tmp_path, monkeypatch):
    from core.world_view import install
    w = install(json.loads(json.dumps(make_world(), default=str)))      # as it is when the sim runs
    monkeypatch.setattr(defs, "BASE", tmp_path)
    monkeypatch.setattr(admin, "world_lock", nullcontext)
    monkeypatch.setattr(admin, "load_world", lambda sid: w)
    monkeypatch.setattr(admin, "save_world", lambda sid, x: None)
    return w


def _raw(f):
    return getattr(f, "__wrapped__", f)


def test_nothing_points_at_them_and_it_can_be_undone(world, tmp_path):
    who = next(iter(world["characters"]))
    ids = [*world["characters"], *world["households"]]
    world["conversations"] = {"c1": {"id": "c1", "participants": [who]}}
    world["mind_shared"] = {"lessons": ["taught to all"]}        # the director's own: not about who lives here
    for k in admin._ALL_ABOUT_CHARACTERS:
        world[k] = {"x": who} if k != "fight_log" else [{"parties": [who]}]
    world["timers"] = [{"owner": "states", "key": "recurring", "due": 1}, {"owner": "insurance_sales", "key": f"call:{ids[-1]}", "due": 1},
                       {"owner": f"body:{who}", "key": "x", "due": 1}]
    world["placed_items"] = {"i1": {"id": "i1", "template_id": "wrapper", "dropped_by": who}}
    before = json.loads(json.dumps(world))
    out = _raw(admin.reset_characters)("default")
    assert out["ok"] and world["characters"] == {} and world["households"] == {}
    left = {k for k, v in world.items() if k not in ("definitions", "_owners") and any(i in json.dumps(v, default=str) for i in ids)}
    assert left <= {"props", "buildings"}, left
    # what the systems count in is whole again the moment they reach it (live 2026-12-28: no written conversation said a line)
    from systems import conversation_health, conversation_loops, mind_review, talk_scripts
    talk_scripts._stats(world)["written"] += 1
    conversation_loops._stats(world)["echoes"] += 1
    assert mind_review.shared(world)["lessons"] == ["taught to all"]
    assert world["_conv_health"] == {} and callable(conversation_health.note)
    assert [t["owner"] for t in world["timers"]] == ["states"] and world["fight_log"] == []
    with gzip.open(tmp_path / "default" / "backups" / out["backup"], "rt") as f:
        assert set(json.load(f)["characters"]) == set(before["characters"])
    assert not _raw(admin.restore_backup)({"name": "../x"}, "default")["ok"]
    assert _raw(admin.restore_backup)({"name": out["backup"]}, "default")["ok"] and set(world["characters"]) == set(before["characters"])


def test_no_backup_no_wipe(world, monkeypatch):
    monkeypatch.setattr(admin, "_backup_before_wipe", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        _raw(admin.reset_characters)("default")
    assert world["characters"]
