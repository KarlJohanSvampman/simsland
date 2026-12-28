# Where they stand politically

Code: `backend/systems/politics_personal.py`, `llm/politics_reader.py`. Data in `definitions.json`: `political_inclinations`, `political_areas`, `politics_rules`. Shown on the inspector's Politics tab.

- Everybody has a conviction (-100 to 100) for each of the five inclinations. The strongest is where they stand now. They begin near 0, from the points their traits and beliefs give, with some chance in it (`persona_spread`). A child gets half of it from the parents.
- From `min_age` they follow 0 to `most_areas` areas closely, the ones that go with their traits, job and worries.
- The areas are the topics of the conversation category `politics`. A new area goes in both places.

## What moves it

| What | Points |
|---|---|
| Agreed with an argument for or against an inclination | `agreed_points` up or down |
| The other came off best | `won_over` for what the other argued for, `lost` for their own |
| Came off best | `held_up` for their own |
| Bad news in an area they follow | `bad_news` of the area |

In an area they follow, all but the news counts `attentive_percent`.

Who comes off best: one point for each argument, half for each question asked and each answered, two for the better arguments. The AI lists the arguments, how the other took them and who argued better; the questions are counted. Less than one point apart: nobody.

## A political point in passing

After a conversation about something else, the AI that judges the impression is told what category and topic it was meant to be about, and says how likely it is (0-100) that the other was making a political point, and in which area. Over `political_point_over`: they take it up the next time they can, within 12 hours, and what was said counts as arguments too.

## Elections

`systems/politics.py`. Each inclination has a party (`inclination` in `political_party_templates`). Every grown-up with an ID votes for the party of the inclination they are surest of. The game runs in real time: a vote every `election_every_days` (182, half a year), after a campaign of `campaign_days` (30). The winner decides the first policy on its agenda and makes promises for its term; bills are voted on by what each grown-up thinks of the policy: `docs/policies.md`.
