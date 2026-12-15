"""Drawers and cabinets hold things and give them up (the user, 2026-12-15). Run: python -m pytest -q tests/test_storage_use.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.storage_use as S                               # noqa: E402

ITEMS = {"fork": {"name": "Fork", "category": "dishware", "stackable": True, "size": 1},
         "knife_table": {"name": "Table Knife", "category": "dishware", "stackable": True, "size": 1},
         "spoon": {"name": "Spoon", "category": "dishware", "stackable": True, "size": 1}}


def _w():
    drawer = {"id": "d1", "template": "kitchen_utensil_drawer", "building_id": "h3"}
    w = {"tick": 50, "props": [drawer], "households": {"hh": {"building_ids": ["h3"]}},
         "definitions": {"item_templates": ITEMS, "prop_templates": {"kitchen_utensil_drawer": {
             "anchors": [{"interaction": "open_storage"}, {"interaction": "grab_item"}],
             "storage": {"slots": 12, "accepted_categories": ["dishware", "kitchenware"]}},
             "lamp": {"anchors": [{"interaction": "toggle_light"}]}}}}
    return w, drawer, {"id": "a6", "held_stack": []}


def test_stocked_once_and_open_shows_it():
    w, d, c = _w()
    assert S.stock(w, d) and not S.stock(w, d)
    line = S.open_storage(c, w, d)
    assert "4 Forks" in line and "4 Spoons" in line and c["cognition"]["staged_knowledge"][-1] == line


def test_not_stocked_outside_a_home():
    w, d, c = _w()
    d["building_id"] = "shop"
    assert not S.stock(w, d)


def test_grab_the_named_thing():
    w, d, c = _w()
    item = S.grab(c, w, d, "a spoon")
    assert item and item["name"] == "Spoon" and c["held_stack"][-1] is item and item["quantity"] == 1
    left = [i for i in d["items"] if i["name"] == "Spoon"][0]
    assert left["quantity"] == 3 and left["id"] != item["id"]


def test_not_there_says_whats_there():
    w, d, c = _w()
    assert S.grab(c, w, d, "corkscrew") is None
    assert "no corkscrew" in c["cognition"]["staged_knowledge"][-1] and "Fork" in c["cognition"]["staged_knowledge"][-1]


def test_the_models_word_becomes_grab_item():
    w, d, c = _w()
    assert S.fit_interaction(w, d, "spoon") == ("grab_item", "spoon")
    assert S.fit_interaction(w, d, "open_storage") == ("open_storage", None)
    assert S.fit_interaction(w, d, "grab_item", {"item": "fork"}) == ("grab_item", "fork")
    assert S.fit_interaction(w, d, "drink") == ("drink", None)                 # generic: left alone
    lamp = {"id": "l", "template": "lamp"}
    assert S.fit_interaction(w, lamp, "switch_on") == ("toggle_light", None)  # not storage: its own interaction
