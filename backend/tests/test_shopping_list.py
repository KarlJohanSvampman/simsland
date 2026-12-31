"""What is missing goes on a shopping list and is left at that; a trip gets it all (systems/wants.py, item_fetch.py).
Run: python -m pytest -q tests/test_shopping_list.py"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from systems import item_fetch as IF, offgrid as OG, wants as W    # noqa: E402

CAT = {"toothbrush": ("Toothbrush", 3.0), "razor": ("Razor", 5.0), "paint_set": ("Paint Set", 42.0), "canvas": ("Canvas", 12.0),
       "brush": ("Brush", 15.0), "vacuum_cleaner": ("Vacuum Cleaner", 89.0)}


@pytest.fixture
def home(monkeypatch):
    told = []
    monkeypatch.setattr("brain.cognition_scheduler.wake_character", lambda c, w, why, data=None, **k: told.append((c["id"], data)))
    monkeypatch.setattr("brain.memory.store_memory", lambda c, text, **k: c.setdefault("memories", []).append({"text": text, "tags": k.get("tags")}))
    monkeypatch.setattr(W, "spendable", lambda c, w: 500.0)
    monkeypatch.setattr("systems.personal_items.pay_from_wallet", lambda c, w, price: True)
    monkeypatch.setattr("systems.personal_items.create_generated_item", lambda tid, w, c=None, owner_id=None: {"id": f"i_{tid}_{len(told)}_{w['n']()}", "template_id": tid, "owner_id": owner_id})
    monkeypatch.setattr("systems.home_stock.storage_in_home", lambda w, h: [])
    monkeypatch.setattr("systems.home_stock.home_buildings", lambda h: {"home"})
    def loose(w, h, it, rooms):
        it["building_id"] = "home"
        w["placed_items"][it["id"]] = it
        return True
    monkeypatch.setattr("systems.home_stock.keep_loose", loose)
    monkeypatch.setattr("systems.home_stock.put_away", lambda *a, **k: None)
    count = iter(range(10 ** 6))
    v = {"id": "viktor", "name": "Viktor", "age": 71, "household_id": "h", "building_id": "home", "inventory": []}
    leo = {"id": "leo", "name": "Leo", "age": 16, "household_id": "h", "building_id": "home", "inventory": []}
    w = {"tick": 10 ** 6, "characters": {"viktor": v, "leo": leo}, "placed_items": {}, "deliveries": [], "definitions": {}, "n": lambda: next(count),
         "households": {"h": {"id": "h", "members": ["viktor", "leo"], "home_id": "home"}},
         "market": {"catalog": {k: {"type": "item", "name": n, "current_price": p, "category": "x"} for k, (n, p) in CAT.items()}}}
    return w, v, leo, told


def test_missing_goes_on_the_list_once_and_is_left_alone(home):
    w, v, _, told = home
    v["active_intentions"] = [{"type": "brush_teeth"}]
    for _ in range(5):
        assert IF.prepare(v, w, "brush_teeth") == "missing"
        w["tick"] += 60
    assert [x["item"] for x in v["wants"]] == ["toothbrush"] and v["wants"][0]["essential"]
    assert len(told) == 1 and len(v["memories"]) == 1 and not v["active_intentions"]
    assert IF.without(v, w, "brush_teeth")
    assert "no use looking for it" in W.prompt_line(v, w)


def test_one_trip_gets_it_all(home):
    w, v, *_ = home
    for a in ("brush_teeth", "shave", "paint"):
        IF.prepare(v, w, a)
    assert not W.due(v, w) or len(v["wants"]) >= W.ENOUGH          # more may join first
    w["tick"] += W.WAIT_S
    assert W.due(v, w)
    got = W.buy_wants(v, w["households"]["h"], w)
    assert {n for n, _ in got} == {"Toothbrush", "Razor", "Paint Set", "Canvas", "Brush"} and not v["wants"]
    assert IF.prepare(v, w, "brush_teeth") == "ok" and not IF.without(v, w, "brush_teeth") and not W.due(v, w)


def test_a_grown_up_gets_what_is_on_a_childs_list(home):
    w, v, leo, _ = home
    IF.prepare(leo, w, "brush_teeth")
    w["tick"] += W.WAIT_S
    assert W.due(v, w) and not W.due(leo, w)
    W.buy_wants(v, w["households"]["h"], w)
    assert not leo["wants"] and IF._find_at_home(leo, w, ["toothbrush"])[0]["owner_id"] == "leo"
    assert IF._find_at_home(v, w, ["toothbrush"])[0] is None       # it's Leo's


def test_the_vacuum_cleaner_is_for_the_whole_house(home):
    w, v, leo, _ = home
    IF.prepare(leo, w, "clean_floors")
    assert IF.prepare(v, w, "clean_floors") == "missing" and not v.get("wants")      # it is on Leo's already
    W.buy_wants(v, w["households"]["h"], w)
    it, _ = IF._find_at_home(leo, w, ["vacuum_cleaner"])
    assert it["shared"] and it["owner_id"] is None and not leo["wants"]
    it["owner_id"], it["shared"] = "viktor", False                 # an old one that somebody paid for
    assert IF._find_at_home(leo, w, ["vacuum_cleaner"])[0] is it


def test_ordered_is_on_its_way_not_missing_again(home, monkeypatch):
    w, v, *_ = home
    monkeypatch.setattr("systems.duties.arm_delivery", lambda *a, **k: None)
    IF.prepare(v, w, "brush_teeth")
    assert W.buy_wants(v, w["households"]["h"], w, method="online") and not v["wants"]
    assert IF.prepare(v, w, "brush_teeth") == "missing" and not v["wants"] and IF.without(v, w, "brush_teeth")


def test_too_little_money_does_not_send_them_out(home, monkeypatch):
    w, v, *_ = home
    IF.prepare(v, w, "brush_teeth")
    w["tick"] += W.WAIT_S
    monkeypatch.setattr(W, "spendable", lambda c, w: 1.0)
    assert not W.due(v, w)


def test_only_when_free_and_not_twice(home):
    w, v, *_ = home
    w["definitions"] = {}
    IF.prepare(v, w, "brush_teeth")
    w["tick"] += W.WAIT_S
    assert OG._list_is_due(v, w)
    v["activity"] = {"type": "cook_recipe"}
    assert not OG._list_is_due(v, w)
    v["activity"] = None
    w["households"]["h"]["_shopping_until"] = w["tick"] + 600
    assert not OG._list_is_due(v, w)


def test_the_old_wishes_and_the_repeated_memories(home):
    w, v, *_ = home
    v["memories"] = [{"text": "there's no toothbrush", "tags": ["missing_item"]}] * 127 + [{"text": "I had soup", "tags": []}] * 2
    v["persistent_desires"] = [{"type": "buy_item", "target": "toothbrush"}, {"type": "buy_item", "target": "clothes"}]
    IF._tidy_missing(v, w)
    assert len(v["memories"]) == 3 and [x["item"] for x in v["wants"]] == ["toothbrush"]
    assert [d["target"] for d in v["persistent_desires"]] == ["clothes"]
