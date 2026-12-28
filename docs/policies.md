# Policies, taxes, diplomacy and promises

Code: `backend/systems/policies.py`, `taxes.py`, `diplomacy.py`, `promises.py`, `politics.py` (parties, bills, elections). Edited on the definitions page: `policy_templates`, `policy_rules`, `tax_rules`, `politics_rules`. Shown in the politics window (🏛).

## A policy template

| Field | What |
|---|---|
| `type` | `subsidy`, `deduction`, `tariff`, `crackdown`, `tax`, `diplomacy`: only a label |
| `area` | one of `political_areas`: who follows it closely |
| `approval` | -100 to 100 for each inclination. Decides who proposes it, who votes for it, and how people take the news |
| `budget_percent` | what it costs (-) or brings in (+), in percent of what the town spends. More or less than 100 in all slowly moves health care, schools, roads, police and poverty |
| `takes_effect_time` | from decision to effect |
| `duration_time` | empty: until it is voted away |
| `in_effect_from_start` | in effect in a new world |
| `chance_percent` | how readily it is proposed, 100 is usual |
| `needs` | `tension_over`: only when tension with some country is above this. `{country}` in the name is that country |
| `conflicts` | these end when this one is decided |
| `effects` | a list, below |

## Effects

| `kind` | Fields |
|---|---|
| `price` | `categories` and/or `items` (item templates), `percent`, `imported_only` (see `imported_categories` in `policy_rules`, or `"imported"` on an item) |
| `cost` | `of`: `rent`, `electricity`, `water`, `gasoline`, `internet`, `food`, `medical`, `school_bus`, `vehicle_tax`, `vehicle_tax_electric`, `illegal_drugs`; `percent`; `who` |
| `income_tax` | `points` (percentage points), `who` |
| `company_tax` | `points`, `industries` (empty: all) |
| `sales_tax` | `points`, `categories` (empty: all) |
| `deduction` | `amount` off a year's income, `per_child`, `who` |
| `payment` | `monthly`, `who` |
| `late_tax` | `percent` more for a late return |
| `crime` | `of`: `any`, `drugs`, `corruption`, `desperate` (hooked or broke); `recruit_percent`: how much more or less it tempts |
| `stat` | `stat` (one of `community_stats_config`, or `crime_solve_rate`, `average_salary_index`), `change`; reached over `stat_change_days` |
| `industry` | `industries`, `percent`: what the companies are worth |
| `tourism` | `percent` visitors: cafés, entertainment and shops follow |
| `threat`, `unrest`, `tension` | `points` |
| `war`, `peace` | nothing more |

`who`, all that is named must fit: `min_children`, `max_children`, `min_household`, `max_household`, `single_parent`, `income_below`, `income_above`, `household_income_below`, `household_income_above`, `age_from`, `age_to`, `employed`, `veteran`, `industries`.

## What people think

`approval`, weighed by how convinced they are of each inclination, plus `stakes_points` when there is something in it for them, or against them. It decides their vote on a bill, how news about it makes them feel, and what they say about it in a conversation about politics.

## Taxes

`tax_rules`: brackets for income, groups that pay more or less, companies, shops, vehicles. Income tax is taken monthly. The return is due on 15 April (`due_date` of the `file_taxes` expectation): in the last week they sit down at a computer or phone for 50 minutes. Deductions count then, and the money comes back. Too late: a charge and no deductions.

## Abroad

- Tension with each country in `policy_rules.countries` wanders around what is usual for it; policies push it.
- The higher the threat, the more likely the town centre is closed off for some days (no cafés, gym, clubs or outings), now and then after an attack.
- Unpopular policies and war bring protests: those strongly against go, and everybody else is held up in traffic.
- War: more work and better business, dearer fuel, news about it every day. Some have served themselves (`veteran_percent`), some have a brother, sister, cousin or friend in the military (`relative_serving_percent`) who may be sent there and may be killed. They take the news of it hardest.

## Promises

The winner of an election is in office until the next one, with seats in the senate by votes. It makes one promise, and one more for each ten percent of the votes above 50. Every 30 days a random number of points (`promise_points_a_month`) is split at random over the promises that aren't done; at 100 a promise is kept. During the campaign (the last `campaign_days`, 30) the party speaks of what it has done and the others of what it hasn't; those who hear it become a little more or less convinced of that party's inclination (`campaign_points`), and that is what they vote by.
