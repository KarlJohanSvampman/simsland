"""Trades (systems/trades.py): terms checked against what each side has; accept settles money, things and information
at once and books treats and favors in both calendars; counters go back the other way; appointments run and close."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from systems import trades as T
from systems import dated_plans as DP

DEFS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    "simulations", "default", "definitions.json")


@pytest.fixture(scope="module")
def defs():
    with open(DEFS) as f:
        return json.load(f)


def _char(cid, name, cash, defs, age=30):
    from systems.personal_items import make_wallet, make_item
    w = {"definitions": defs}
    return {"id": cid, "name": name, "age": age, "x": 5, "y": 5, "relationships": {}, "memories": [],
            "inventory": [make_wallet(cash, owner_id=cid), make_item("bicycle" if "bicycle" in defs["item_templates"]
                                                                     else "book", world=w, owner_id=cid)],
            "schedule": {"week": {}}, "dated_plans": []}


@pytest.fixture
def world(defs, monkeypatch):
    import brain.cognition_scheduler as CS
    monkeypatch.setattr(CS, "wake_character", lambda *a, **k: None)
    a, b, d = _char("a", "Ann", 200, defs), _char("b", "Bob", 50, defs), _char("d", "Dan", 0, defs)
    w = {"tick": 1000, "definitions": defs, "calendar": {"year": 2026, "month": 12, "day": 5, "hour": 10, "minute": 0,
                                                         "weekday": "Saturday"},
         "characters": {"a": a, "b": b, "d": d}, "proposals": {}}
    return w


def test_check_terms_keeps_only_real_things(world):
    a, b = world["characters"]["a"], world["characters"]["b"]
    item_b = b["inventory"][1]["id"]
    raw = {"give": [{"kind": "money", "amount": 30}, {"kind": "item", "item_id": "nope"},
                    {"kind": "treat", "treat_id": "out:dinner"}],
           "get": [{"kind": "item", "item_id": item_b}, {"kind": "info", "about_id": "d", "topic": "the money"},
                   {"kind": "favor", "what": "help me move the sofa", "minutes": 90}],
           "when": {"day": "tomorrow", "time": "19:00"}, "summary": "a deal"}
    t = T.check_terms(world, a, b, raw)
    assert [e["kind"] for e in t["give"]] == ["money", "treat"] and t["give"][1]["price"] == 40
    assert [e["kind"] for e in t["get"]] == ["item", "info", "favor"]
    assert "dinner at a restaurant" in T.describe(world, t["give"])
    kid = _char("k", "Kid", 5, world["definitions"], age=12)
    assert "out:drinks" not in {o["id"] for o in T.treat_options(world, a, kid)}


def test_accept_settles_and_books(world):
    a, b = world["characters"]["a"], world["characters"]["b"]
    a["memories"].append({"text": "I saw Dan take money from the till.", "people": ["d"], "importance": 0.6,
                          "tags": ["observation"]})
    item_b = b["inventory"][1]["id"]
    terms = T.check_terms(world, a, b, {
        "give": [{"kind": "money", "amount": 30}, {"kind": "info", "about_id": "d", "topic": "money"},
                 {"kind": "treat", "treat_id": "out:dinner"}],
        "get": [{"kind": "item", "item_id": item_b}, {"kind": "favor", "what": "help me move the sofa", "minutes": 60}],
        "when": {"day": "tomorrow", "time": "19:00"}})
    import systems.learned_about as LA
    told = []
    LA.learned_about, orig = (lambda c, w, s, f, src, believe=1.0: told.append((c["id"], s, f))), LA.learned_about
    try:
        p = T.propose_trade(a, world, b, "words", terms=terms)
        assert "offers you a deal" in T.offer_note(world, p, b)
        T.respond_trade(b, world, p["id"], "accept")
    finally:
        LA.learned_about = orig
    from systems.personal_items import wallet_cash, get_item_by_id
    assert wallet_cash(a) == 170 and wallet_cash(b) == 80
    assert get_item_by_id(a, item_b) and not get_item_by_id(b, item_b)
    assert told and told[0][:2] == ("b", "d") and "till" in told[0][2]
    trade = list(world["trades"].values())[0]
    appts = trade["appointments"]
    assert {ap["kind"] for ap in appts} == {"treat", "favor"}
    dinner = [ap for ap in appts if ap["kind"] == "treat"][0]
    assert dinner["date"] == "2026-12-06" and dinner["start"] == "19:00"
    for c in (a, b):
        assert sum(1 for pl in c["dated_plans"] if pl["activity"] == "trade_appointment") == 2
    favor = [ap for ap in appts if ap["kind"] == "favor"][0]
    assert favor["by"] == "b" and favor["for"] == "a"
    assert (favor["date"], favor["start"]) != (dinner["date"], dinner["start"])


def test_counter_goes_back(world, monkeypatch):
    a, b = world["characters"]["a"], world["characters"]["b"]
    terms = T.check_terms(world, a, b, {"give": [{"kind": "money", "amount": 10}],
                                         "get": [{"kind": "item", "item_id": b["inventory"][1]["id"]}]})
    p = T.propose_trade(a, world, b, "ten for your thing", terms=terms)
    monkeypatch.setattr(T, "terms_from_words", lambda g, t, w, text: T.check_terms(w, g, t, {
        "give": [{"kind": "item", "item_id": b["inventory"][1]["id"]}], "get": [{"kind": "money", "amount": 25}]}))
    p2 = T.respond_trade(b, world, p["id"], "make it 25 and it's yours")
    assert p["status"] == "resolved" and p2["proposer_id"] == "b" and p2["params"]["round"] == 1
    assert "trades" not in world


def test_broke_payer_falls_through(world):
    a, d = world["characters"]["a"], world["characters"]["d"]
    terms = {"give": [{"kind": "item", "item_id": a["inventory"][1]["id"], "name": "x"}],
             "get": [{"kind": "money", "amount": 40}], "when": None, "summary": ""}
    p = T.propose_trade(a, world, d, "", terms=terms)
    T.respond_trade(d, world, p["id"], "yes")
    assert p.get("trade_failed") and a["inventory"][1]["id"] == terms["give"][0]["item_id"]


def test_favor_appointment_kept_and_broken(world, monkeypatch):
    a, b = world["characters"]["a"], world["characters"]["b"]
    trade = {"id": "tr1", "terms": {"when": None}}
    e = {"kind": "favor", "what": "fix the bike", "minutes": 60}
    appt = T.book(world, trade, b, a, e)
    assert appt and appt["date"] == "2026-12-05"
    world["calendar"].update(hour=int(appt["start"][:2]), minute=int(appt["start"][3:]))
    T.on_appointment(b, world, {"appointment_id": appt["id"]})
    assert any(i["type"] == "do_favor" for i in b.get("active_intentions") or [])
    T.sweep(world)                                         # together (same spot)
    world["calendar"]["hour"] += 2
    T.sweep(world)
    assert appt["state"] == "done" and b["relationships"]["a"]["favors"]
    appt2 = T.book(world, trade, b, a, dict(e))
    world["calendar"].update(hour=int(appt2["start"][:2]), minute=int(appt2["start"][3:]))
    b["x"] = 60
    T.sweep(world)
    world["calendar"]["hour"] += 2
    import systems.grievances as G
    monkeypatch.setattr(G, "add_grievance", lambda *a, **k: None)
    T.sweep(world)
    assert appt2["state"] == "broken" and a["relationships"]["b"]["trust"] < 0


def test_treat_pays_for_both_offgrid(world, monkeypatch):
    a, b = world["characters"]["a"], world["characters"]["b"]
    import systems.offgrid as O
    sent = []
    monkeypatch.setattr(O, "send_offgrid", lambda c, w, reason, minutes: sent.append((c["id"], reason)) or True)
    e = [o for o in T.treat_options(world, a, b) if o["id"] == "out:movie"][0]
    appt = T.book(world, {"id": "tr2", "terms": {"when": None}}, a, b, {"kind": "treat", **e})
    T.on_appointment(a, world, {"appointment_id": appt["id"]})
    T.on_appointment(b, world, {"appointment_id": appt["id"]})
    from systems.personal_items import wallet_cash
    assert wallet_cash(a) == 170 and wallet_cash(b) == 50 and sent == [("a", "leisure"), ("b", "leisure")]
