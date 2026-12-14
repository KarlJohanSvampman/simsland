"""db.reads_world: a read-only route reads the live world with no copy of the whole world, gets the static map and
definitions alongside on a gateway (the replica world carries neither), and hands back a copy of only its answer."""
import pytest

import db
from core import world_state


@pytest.fixture
def replica(monkeypatch):
    sim = "t_reads_world"
    world_state._residents.pop(sim, None)
    world_state.install_replica(sim, {"tick": 7, "characters": {"a": {"name": "Ann", "inventory": [{"id": "w"}]}}})
    static_key = next(iter(world_state._static_keys()))
    monkeypatch.setitem(db._static_world_cache, sim, {static_key: {"marker": 1}})
    monkeypatch.setattr("core.definitions.load_definitions", lambda s: {"defs": True})
    yield sim, static_key
    world_state._residents.pop(sim, None)


def test_route_sees_live_world_with_static_and_definitions(replica):
    sim, static_key = replica
    seen = {}

    @db.reads_world
    def route(char_id: str, sim_id: str = "default"):
        w = db.load_world(sim_id)
        seen["static"] = w.get(static_key)
        seen["defs"] = w.get("definitions")
        seen["live"] = w["characters"] is world_state.resident(sim_id)["characters"]
        return w["characters"][char_id]

    out = route(char_id="a", sim_id=sim)
    assert out == {"name": "Ann", "inventory": [{"id": "w"}]}
    assert seen == {"static": {"marker": 1}, "defs": {"defs": True}, "live": True}
    out["inventory"].append("x")                       # the answer is a copy: the live world is untouched
    assert world_state.resident(sim)["characters"]["a"]["inventory"] == [{"id": "w"}]
    assert static_key not in world_state.resident(sim)  # and the static map was never put in it
    assert "definitions" not in world_state.resident(sim)


def test_overlay_is_gone_after_the_route(replica):
    sim, _ = replica

    @db.reads_world
    def route(sim_id: str = "default"):
        return db.load_world(sim_id).get("tick")

    assert route(sim_id=sim) == 7
    assert getattr(world_state._local, "overlay", None) is None
    assert not world_state.holding()
