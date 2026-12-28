# Meters, tags, needs, traits and states of mind

Everything here is data in `simulations/<sim>/definitions.json`, editable in the Definitions page. Code: `backend/systems/meters.py` and `backend/systems/states.py`.

| Section | What an entry says |
|---|---|
| `meter_templates` | `decay_per_hour` (points lost every hour), `per_hour` (points by what they are doing), `opposite_of` |
| `tag_templates` | `meters`: points this tag adds to, or (negative) takes off, any number of meters |
| `need_templates` | `when_met` (points, once), `while_unmet_per_hour` (points), `unmet_modifiers` (percent, while unmet), `unmet_at` (0-100). `food` and `sleep` are `daily` |
| `trait_templates` | `kind` (`permanent`, `dynamic`, `both`), `meter_modifiers` (percent on whatever is added to a meter), `makes_likelier`, `put_to_ai` |
| `state_templates` | `severity`, `from` (points for each meter at 100), `enter`, `leave`, `dynamic_traits`, `strength`, `need_priority` (percent), `default` |

## Rules

- One state at a time, looked at once an hour. While it holds, only a more severe one can take over. When it ends, all are looked at, the most severe first. None applies: the `default` one.
- To start a state, a meter counts at its highest since the last look. To stay in it, as it is now.
- Percentages count on points **added**, never on points taken off. Several multiply (limits: 10% and 400%). On `focus`, which is worked out, they count on the meter itself.
- The same tag again within six hours counts half, then a quarter.
- Food and sleep can't be made less important by a state once hunger or fatigue reaches 90.

## Where a tag comes from

- the tags of any memory a character stores
- a finished activity: its id and its category (`read_book`, `exercise`)
- a line said: `got_` + the speech act for the one it was said to, `gave_` for the speaker (`got_compliment`)
- a grievance: `wronged_` + its type (`wronged_betrayed`). Without such a tag it adds anger by how bad it was
- events: see the end of `systems/meters.py` (`hired`, `walked_in_on`, `real_talk`, ...)

## Usable in a state besides the meters

`lasting_stress` (a slow average), `unmet_needs`, `worries`, `illness`, `substances`, `stimulants`, `family_pressure`: worked out from things measured elsewhere.
