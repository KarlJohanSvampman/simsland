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

| `expectation_templates` | `impressions`: `self_met`, `self_failed`, `others_met`, `others_failed`, each `{impression: percent}` |
| `expectation_outcomes` | the same for any `agreement`, and for any `expectation` that has none of its own |

## What moves what

impressions, activities, needs, time passing → **meters** → **states of mind** → **percentages** on what is added to meters

- No meter moves another. A state has `meter_modifiers`, like a trait.
- Code never adds points itself. It says what happened (`felt` / `happened` in `systems/meters.py`) and `event_templates` says which impressions that is.
- Focus starts at 80, falls 2 an hour awake, rises 8 an hour asleep; impressions, activities and unmet needs move it too.

## Rules

- One state at a time, looked at once an hour. While it holds, only a more severe one can take over. When it ends, all are looked at, the most severe first. None applies: the `default` one.
- Meters count as they are at that moment, both to start a state and to stay in it.
- Percentages count on points **added**, never on points taken off. Several multiply (limits: 10% and 400%).
- The same impression or activity again within six hours counts half, then a quarter.
- Food and sleep can't be made less important by a state once hunger or fatigue reaches 90.

## When the AI is asked for an impression

It gets who they are, their state of mind, what they know of the other, and what their beliefs lean towards. Earlier impressions are not told to it, nor counted. It has to copy the words or the deed that gives the impression; an unkind one that rests on nothing said or done becomes `ordinary`. Names called through the house are not judged. It must choose one to three from `impression_templates`, `ordinary` included.

- **A conversation is over**: each participant judges the whole of it, once it has been read and tagged.
- **They overheard one** (three lines or more, clearly enough): one judgement of who said most, or most about them.
- **They saw someone do something**: once a day per person and activity. What piles up in 20 minutes about one person is judged together.
- **They are back from off the grid**: the summary of the trip, for how it was for them. Shown with the trip in the Off-Grid tab.
- At most 25 a day per character besides their own conversations.

The answer moves their meters, is logged under `c["impressions"][other]` and is kept with the memory: the one of that conversation, or a new one for something seen (not for `ordinary`). Without an answer there is no impression.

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

## Conviction

How firmly each belief is held, -100 to 100 (`backend/systems/conviction.py`; shown on the inspector's Beliefs tab). Numbers in `belief_rules`:

- A belief starts at `start` (0). Above `fundamentalist_above` (50) they are a fundamentalist believer, and spread it twice as fast.
- Below `drop_below` (-50) there is a daily chance it goes: `drop_chance` percent at the line, 100 at -100. The strongest candidate takes its place.
- A candidate is a belief picked up from others. It starts at `candidate_start` (-25). Above `adopt_above` (-1) there is a daily chance it becomes theirs, from `adopt_chance` percent. It never pushes out one they are surer of.
- What moves it: an impression of someone that fits the belief (`confirmed`), fits it less (`unconfirmed`) or goes against it (`contradicted`), and time with people who believe it (`from_others`).
- It scales how much the belief leans on impressions: nothing at -100, double at 100.

## Expectations and agreements

Met or failed, no AI is needed: the definitions say which impressions it leaves.

- On themselves: `self_met` / `self_failed`. On whoever it was owed to: `others_met` / `others_failed`, about the one who did or didn't.
- When someone else is to blame for a missed expectation, only `others_failed` counts, towards them.
- An agreement counts by how much it matters to whoever asked for it (importance 3 = 100%, 5 = 167%).
- The same outcome of the same thing counts once per 12 hours. Failures are kept as memories.

## Usable in a state besides the meters

`lasting_stress` (a slow average), `unmet_needs`, `worries`, `illness`, `substances`, `stimulants`, `family_pressure`: worked out from things measured elsewhere.

## No dice for what they feel or do

`backend/systems/build_up.py`. Dice are for what nobody has a hand in: illness, accidents, luck, how well something succeeds, the weather, the town, people who aren't characters. For characters:

- `builds`: a reason adds up, each time by how strong it is, and at 1 it happens. Without a reason it ebbs away. Falling for someone, starting to drink, being tempted to cheat, turning to crime, getting over a depression, going home after a fight.
- `systems/contested_checks.py`: a compliment, joke, flirt, argument, guilt trip or threat lands by how the two feel about each other, their mood and their nature.
- `leans`: a choice made once goes the way they are more inclined to: staying home sick, taking a bribe, agreeing to leave.
- `pick` / `taste`: the option there is most reason for; with nothing to choose by, always the same for the same person.

The hourly look at the state of mind (`systems/states.py::hour`) also covers what it leads to: self-pity (wanting help, others seeing it, both from a threshold give or take 5 points) and a new way to cope.

Still by chance, because they were asked for that way: dropping and adopting beliefs, topic lists, the weekly larger decision, and which memories fade.

Every roll left in the code is listed by reason in `backend/tests/test_dice_list.py`, which fails when a new one appears.

## When checks run

Daily checks that can lead to something run for each person at a random time between 9 and 17, and the hourly state check 1-60 minutes into the hour (`backend/core/spread.py`). A plan waits for sleep, work, meals, the toilet or a conversation; a less important activity is dropped and picked up again afterwards (`backend/systems/making_room.py`).

## Standing at things

A prop can say where it is used from (an anchor with `dx` / `dy`). Without one, `systems/prop_spots.py` works it out: the free tile next to it, in front first, never through a wall; chairs, beds, the shower and the like are used from inside. Every 3 seconds anybody standing in something steps out of it.

## When it boils over

Anger against self-control decides that it boils over (`systems/impulse.py`); being pestered asks too (`systems/pestering.py`). What they do is the AI's answer (`systems/outburst.py`): keep it in, walk away, say it, shout, insult, threaten, slam something, shove or hit. No answer: nothing happens. A child under 13 only ever gets words from someone older.
