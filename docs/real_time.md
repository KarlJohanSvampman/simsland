# Real time

The game runs in real time at speed x1: one count of `world["tick"]` is one second. Nobody looking at the game should
see that count. Two rules follow.

## 1. Things take as long as they do in life

| What | How often / how long |
| --- | --- |
| Share prices | every hour, weekdays 9-17 |
| Buying and selling shares | once a day per person, at a random time |
| Shop prices | once a day |
| Staff leaving, jobs opening | checked once a day |
| Job ads | stand for 2-6 weeks, then someone unseen gets the job |
| A work year (experience, raises) | 365 days |
| News | a round every four hours, a few headlines a day |
| Crises | 10-28 days, recovery 60 days |
| Influence of friend groups and rank | once a day |
| Elections | every 182 days, campaign the last 7, policy effects after 30 |
| Taxes | taken monthly, declared by 15 April (`due_date` of the `file_taxes` expectation) |
| Opinions drifting to extremes | checked once a day |
| Pregnancy and parental leave | weeks and months |
| Germs | 30-60 minutes in the air, 3 hours on surfaces |

A world saved before this is adjusted once when it is loaded (`backend/systems/real_time.py`).

For something new that happens daily or hourly: use `core/spread.py`, so that people don't all do it at the same second.

## 2. Pages show times in words

`frontend/src/time.js` turns lengths into "2 hours" and moments into "28 Dec 2026, 11:02". Use it for anything a page
shows, raw data included (`toHuman`). The definitions page shows `duration_time: "2 hours"` and saves
`duration_ticks: 7200`; typing `1.5 hours` or `3 days` works. Pages without the live world ask `/api/clock`.
