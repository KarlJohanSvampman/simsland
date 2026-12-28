# Meters, impressions, beliefs, needs, traits and states of mind

Everything here is data in `simulations/<sim>/definitions.json`, editable in the Definitions page. Code: `backend/systems/meters.py`, `impressions.py`, `belief_bias.py` and `states.py`. Every meter reads 1-100.

| Section | What an entry says |
|---|---|
| `meter_templates` | `decay_points` lost every `decay_every_hours` (1, 3, 6, 24..., by the clock from midnight), `grown_ups_only`, `per_hour` (points by what they are doing), `opposite_of` |
| `impression_templates` | How something is perceived. `description` (what the AI goes by), `meters` (points for someone it is aimed at), `meters_witnessed` (for someone who only saw or overheard it), `adult` (never by or about anyone under 18, or between relatives), `for_ai: false` (only life events give it) |
| `event_templates` | `impressions`: `{impression: percent}` for what happens to them with nobody to judge (hired, a death), and for the tags of memories |
| `activity_templates` | `meters`: points for the one who does it, once, when finished. `noteworthy: false`: seeing it leaves no impression. `tags`: for beliefs |
| `belief_templates` | `impressions`: rules for what the belief makes likelier (below) |
| `need_templates` | `when_met` (points, once), `while_unmet_per_hour` (points), `unmet_modifiers` (percent, while unmet), `unmet_at` (0-100). `food` and `sleep` are `daily` |
| `trait_templates` | `kind` (`permanent`, `dynamic`, `both`), `meter_modifiers` (percent on whatever is added to a meter), `makes_likelier`, `put_to_ai` |
| `state_templates` | `severity`, `from` (points for each meter at 100), `enter`, `leave`, `dynamic_traits`, `strength`, `need_priority` (percent), `default` |

## Rules

- One state at a time, looked at once an hour. While it holds, only a more severe one can take over. When it ends, all are looked at, the most severe first. None applies: the `default` one.
- To start a state, a meter counts at its highest since the last look. To stay in it, as it is now.
- Percentages count on points **added**, never on points taken off. Several multiply (limits: 10% and 400%). On `focus`, which is worked out, they count on the meter itself.
- The same impression or activity again within six hours counts half, then a quarter.
- Food and sleep can't be made less important by a state once hunger or fatigue reaches 90.

## When the AI is asked for an impression

It gets who they are, their state of mind, what they know of the other, earlier impressions, and what their beliefs lean towards. It must choose one to three from `impression_templates`, `ordinary` included.

- **A conversation is over**: each participant judges the whole of it, once it has been read and tagged.
- **They overheard one** (three lines or more, clearly enough): one judgement of who said most, or most about them.
- **They saw someone do something**: once a day per person and activity. What piles up in 20 minutes about one person is judged together.
- At most 25 a day per character besides their own conversations.

The answer moves their meters, is logged under `c["impressions"][other]`, is told to them in later prompts ("lately came across as rude (3 times)"), and is kept with the memory: the one of that conversation, or a new one for something seen (not for `ordinary`). Without an answer there is no impression.

## Belief rules

```json
{"about": ["household"], "has": {"sex": "male"}, "tags": ["cleaning"], "impressions": {"careless": 60, "kindness": -30}}
```

- Everything a rule names must fit. For either-or, write two rules.
- `about`: `everyone`, or any of `household`, `spouse`, `children`, `parents`, `siblings`, `family`, `friends`, `strangers`.
- `has`: `trait` (mind or appearance), `sex`, `sexual_orientation`, `gender_identity`, `skin_tone`, `obesity` (underweight, slim, average, overweight, obese), `belief`, `religion`, `age_group`, or any other field (`job.title`, `{"age": {"min": 60}}`). A list means any of them. `same` / `different` compare with their own.
- Orientation, gender identity and beliefs count only once they know the person (housemate, family, or familiarity 40).
- `tags`: any of these must be involved. For a conversation, its tags; the AI that reads conversations is told which ones matter to someone. For something seen, the activity's id, category and `tags`; a match also makes an everyday activity worth noticing.
- `impressions`: how much likelier, 1-100; negative for less likely. It is put to the AI as a leaning, not rolled.

## Usable in a state besides the meters

`lasting_stress` (a slow average), `unmet_needs`, `worries`, `illness`, `substances`, `stimulants`, `family_pressure`: worked out from things measured elsewhere.
