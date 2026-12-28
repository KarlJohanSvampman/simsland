"""A second for a second (systems/real_time.py). Run: python -m pytest -q tests/test_real_time.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import sim_loop                                                # noqa: E402,F401
from core.flow import JOBS                                     # noqa: E402
from test_self_pity import DEFS, wc                            # noqa: E402,F401
from systems import contagion, crisis, jobs, power, real_time as RT, stock_market  # noqa: E402

DAY = 86400


def test_nothing_that_takes_days_is_done_every_minute():
    kind = {j["name"]: j for j in JOBS}
    for n in ("market", "faction", "hierarchy", "investments"):
        assert kind[n].get("daily") is not None, n
    assert kind["stocks"].get("hourly") is not None and kind["crisis"].get("hourly") is not None and kind["news"]["every"] == 4 * 3600
    assert all(c["duration"] >= 10 * DAY for c in crisis.CRISES.values())
    assert jobs._ticks_to_years(365 * DAY) == 1.0


def test_jobs_once_a_day_and_an_ad_stands_for_weeks(wc):
    w, *_ = wc
    w["definitions"].update(company_templates=DEFS["company_templates"], job_templates=DEFS["job_templates"])
    w["calendar"].update(year=2026, month=12, day=28)
    w.update(company_slots={}, job_listings=[])
    jobs.generate_job_listings(w)
    n = len(w["job_listings"])
    assert n > 20 and all(14 * DAY <= l["expires_tick"] - w["tick"] <= 42 * DAY for l in w["job_listings"])
    jobs.tick_job_market(w)
    after = len(w["job_listings"])
    for _ in range(60):
        jobs.tick_job_market(w)
    assert len(w["job_listings"]) == after < n + 40
    staff = lambda: sum(s["filled"] for c in w["company_slots"].values() for s in c.values())
    for d in range(1, 200):                                      # half a year on they are still staffed
        w["calendar"].update(month=1 + d // 28, day=1 + d % 28)
        w["tick"] += DAY
        jobs.tick_job_market(w)
    cap = sum(s["capacity"] for c in w["company_slots"].values() for s in c.values())
    assert cap * .55 < staff() <= cap and len(w["job_listings"]) > 5


def test_a_week_of_share_prices_is_a_week(wc):
    w, *_ = wc
    w["definitions"].update(company_templates=DEFS["company_templates"])
    w.update(stocks={}, stock_sector_trends={}, news=[])
    stock_market.init_stocks(w)
    before = {k: s["price"] for k, s in w["stocks"].items()}
    for _ in range(45):
        stock_market.update_stocks(w)
    moved = sorted(abs(s["price"] / before[k] - 1) for k, s in w["stocks"].items())
    assert moved[len(moved) // 2] < .08 and moved[-1] < .35


def test_what_it_left_behind_is_put_right_once(wc):
    w, c, r = wc
    c.update(industry_experience={"tech": 8760 * 3}, current_job_start_tick=-8760, opinions={"police": [{"stance": 1.0}], "taxes": [{"stance": .3}]})
    w.update(stocks={"x": {"price": 5, "base_price": 100, "history": [1]}}, active_crises=[1])
    w.pop("_real_time_v", None)
    RT.repair(w)
    RT.repair(w)
    assert jobs._ticks_to_years(c["industry_experience"]["tech"]) == 3.0 and c["current_job_start_tick"] == -365 * DAY
    assert [c["opinions"][k][0]["stance"] for k in ("police", "taxes")] == [.5, .3] and w["stocks"]["x"]["price"] == 100 and not w["active_crises"]


def test_a_date_not_a_tick(wc):
    w, *_ = wc
    w["calendar"] = {"year": 2026, "month": 12, "day": 28, "hour": 14, "minute": 30}
    assert RT.date_at(w, w["tick"] + DAY + 600) == "Tuesday 29 December at 14:40" and RT.date_at(w, None) == "some time soon"


def test_old_and_new_chargers_and_a_cold_in_the_house():
    assert power.charge_rate({"charges_per_tick": .8}) == power.charge_rate({"charges_per_minute": .8}) == .8
    hour = 1 - (1 - contagion.AIRBORNE_RISK["close"]) ** 240
    assert .3 < hour < .5 and contagion.AIRBORNE_LINGER_TICKS == 1800


def test_taxes_are_due_on_15_april():
    from systems import expectations as E
    w = {"tick": 0, "definitions": {"expectation_templates": DEFS["expectation_templates"]}}
    cal = lambda y, m, d: {"year": y, "month": m, "day": d, "hour": 0, "minute": 0}   # noqa: E731
    due = E._yearly_due("file_taxes", w, cal(2026, 12, 28))
    assert str(due) == "2027-04-15" and E._current_period_key("yearly", cal(2026, 12, 28), due) == "2027"
    assert str(E._yearly_due("file_taxes", w, cal(2027, 4, 15))) == "2027-04-15"      # the day itself still counts
    assert str(E._yearly_due("file_taxes", w, cal(2027, 4, 16))) == "2028-04-15"
    start, end = E._fallback_window("yearly", cal(2027, 4, 1), w, E._yearly_due("file_taxes", w, cal(2027, 4, 1)))
    assert start == 8 * DAY and end == 15 * DAY
