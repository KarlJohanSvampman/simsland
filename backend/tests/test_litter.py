"""Mess you can see (the user, 2026-12-15). Run: python -m pytest -q tests/test_litter.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.litter as L                                   # noqa: E402


def _w():
    a = {"id": "char_a", "name": "Anthony Carter", "first_name": "Anthony", "household_id": "hh", "age": 36,
         "building_id": "h3", "room_id": "h3:kitchen", "x": 5, "y": 5, "traits": ["impatient"]}
    k = {"id": "char_k", "name": "Christopher Carter", "first_name": "Christopher", "household_id": "hh", "age": 9,
         "building_id": "h3", "room_id": "h3:kitchen", "x": 6, "y": 5, "traits": ["messy"]}
    w = {"tick": 1000, "characters": {"char_a": a, "char_k": k}, "props": [], "placed_items": {},
         "households": {"hh": {"building_ids": ["h3"], "members": ["char_a", "char_k"]}}}
    return w, a, k


def test_kinds():
    assert L.kind_for({"template_id": "bag_of_chips_open", "name": "Bag of Chips"}) == "wrapper"
    assert L.kind_for({"template_id": "can_of_soda"}) == "can"
    assert L.kind_for({"template_id": "bottle_of_beer"}) == "bottle"
    assert L.kind_for({"dish_name": "Lasagna"}) == "dirty_plate"
    assert L.kind_for({"resource_type": "MEAL"}) == "dirty_plate"
    assert L.kind_for({"template_id": "takeout_pizza"}) == "takeout_box"
    assert L.kind_for({"name": "Pack of Cigarettes"}) == "butt"
    assert L.kind_for({"template_id": "toothbrush"}) is None


def test_left_lying_is_an_item_and_dirties_the_room():
    w, a, k = _w()
    class R:
        def __init__(self, v): self.v = v
        def random(self): return self.v
    assert L.on_consumed(k, w, {"template_id": "can_of_soda"}) is None
    item = L.on_consumed(k, w, {"template_id": "can_of_soda"})   # a messy kid (0.7): the second one is left lying
    assert item and item["id"] in w["placed_items"] and item["object_type"] == "litter_can" and item["left_by"] == "char_k"
    assert L.cleanliness_penalty(w, "h3:kitchen") == L.LITTER_COST
    tidy = dict(a, traits=["organized"])                               # 0.08: put away
    assert L.on_consumed(tidy, w, {"template_id": "can_of_soda"}, rng=R(0.5)) is None


def test_blame_only_whoever_left_it():
    w, a, k = _w()
    assert L.who_to_blame(w, a, "h3:kitchen") is None                  # nothing lying: nobody to blame
    other = {"id": "char_r", "household_id": "hh", "building_id": "h3", "room_id": "h3:kitchen", "x": 1, "y": 1}
    w["characters"]["char_r"] = other
    L.place(w, other, "wrapper")
    assert L.who_to_blame(w, a, "h3:kitchen") is other


def test_child_doesnt_blame_and_tidy_picks_up(monkeypatch):
    w, a, k = _w()
    it = L.place(w, a, "wrapper")                                      # the grown-up's wrapper
    monkeypatch.setattr("systems.family_roles.is_child", lambda c: c.get("age", 30) < 13)
    assert L.react(k, w, rng=random.Random(0)) is None                 # a child doesn't clear up after others
    got = L.tidy(a, w, it)                                             # right next to it: picked up
    assert got == ("picked_up", it["id"]) and it["id"] not in w["placed_items"]


def test_clean_room_clears_it():
    w, a, k = _w()
    L.place(w, k, "can")
    L.place(w, k, "wrapper")
    L.clear_zone(w, "h3:kitchen")
    assert not w["placed_items"]
