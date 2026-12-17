"""A workday alarm for everyone with a job; a lost job leaves no work in the schedule; today's reason for a miss."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from systems import work_attendance as W
from systems import jobs


def world(minute, weekday="wednesday"):
    return {"tick": 1000, "calendar": {"year": 2026, "month": 12, "day": 16, "hour": minute // 60, "minute": minute % 60,
                                       "minute_of_day": minute, "weekday": weekday}, "characters": {}}


def char():
    week = {d: [{"start": "23:00", "end": "07:00", "activity": "sleep"}, {"start": "09:00", "end": "13:00", "activity": "work"}]
            for d in ("monday", "tuesday", "wednesday", "thursday", "friday")}
    week["saturday"] = [{"start": "23:00", "end": "07:00", "activity": "sleep"}]
    return {"id": "a", "age": 40, "employed": True, "job": {"id": "senior_host", "title": "Senior Host"},
            "schedule": {"week": week}, "active_intentions": [{"type": "keep_job"}, {"type": "drink"}]}


c = char()
assert W.work_alarm_minute(c, world(300)) == 480                  # 9:00 shift -> 8:00 alarm
assert W.next_work_alarm_minute(c, world(300)) == 480
assert W.next_work_alarm_minute(c, world(1400)) == 480             # tonight: tomorrow's (thursday)
assert W.next_work_alarm_minute(c, world(1400, "friday")) is None  # no shift on saturday
c["phone_alarm"] = {"minute_of_day": 420}
assert W.work_alarm_minute(c, world(300)) is None                 # their own rings first
c["phone_alarm"] = {"minute_of_day": 500}
assert W.work_alarm_minute(c, world(300)) == 480
c["employed"] = False
assert W.work_alarm_minute(c, world(300)) is None
print("alarm ok")

c = char()
c["employed"] = False
jobs.clear_ended_jobs({"characters": {"a": c}, "tick": 5})
assert c["job"] == {} and not any(b["activity"] == "work" for d in c["schedule"]["week"].values() for b in d)
assert [i["type"] for i in c["active_intentions"]] == ["drink"]
from systems.scheduling import _calc_min_work_hours
assert _calc_min_work_hours(c, {"households": {}}) == 0.0
print("all passed")
