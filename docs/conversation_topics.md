# What they like to talk about

Code: `backend/systems/topic_lists.py` (the lists), `topic_facts.py` (what they really have to say), `llm/topic_reader.py` (two small AI questions). Data in `definitions.json`: `conversation_categories`, `conversation_rules`, and `liked_topics` / `excluded_topics` on a trait.

## The lists

Each character has a list of up to 10 categories for every person they know. The top one is what they bring up first.

| When | What happens |
|---|---|
| Talked about with someone | To the bottom of the list for that person, time and count noted. For the one it was brought up to: to the top of their lists for everyone else |
| Overheard | To the top of all the listener's lists |
| Read the news (once a day) | `news_lift_chance` percent: news to the top of all their lists |
| Turned down | To the bottom, and counted |
| Hourly (at a random minute) | The top one stays. The rest are ordered by how long ago it was, the longest second |
| Daily (at a random time) | The bottom one is replaced by a random one from the pool. Categories a trait likes are likelier |

`excluded_topics` on a character: categories (`beliefs`) or topics (`romance/sex`) that never get on a list. Two random ones to begin with (`never_interesting`), more by hand on the Topics tab, and those their traits add.

## Starting a conversation

1. Something that needs dealing with goes first: asking for a favor, setting a limit, comfort, flirting, or a strong enough wish to clear the air or be reassured (`need_strength`).
2. Otherwise the AI gets the top category, its topics and what the character really has to say on each. It picks a topic and makes up the subject.
3. What the opener turned out to be about is what the AI said it picked, else a second small question to the AI. A practical matter ("Dinner's ready!") skips the lists.
4. Its place on the listener's list decides: 1 to `eager_until` a full conversation, further down a short one, not on it a polite no. Then there is a `suggest_chance` percent chance that they suggest the top of their own list. If the first one has that too, the conversation is about that.
5. A shared interest raises both their standing by `common_interest_standing`, once a day per category.

On a call with nothing said yet, the lists are compared when it is picked up.

## Beliefs

The one they are surest of. If the other believes it too, both gain `belief_shared` conviction. If not, the AI judges who argued better, and the loser gets `belief_lost`: on the belief itself, or for the one who was being convinced, on their own belief of the same kind (else their firmest). The belief they were argued into gains `belief_won_over`, as a candidate.

## A topic in `conversation_categories`

`description` is what the AI goes by. `facts`: names from `topic_facts.py`. `needs_facts`: not offered without any. `min_age`, `closeness` (0-3), `together` (`household`, `peers`: both grown-ups or both teens, `grown_ups_not_family`), `act`.

## The news

`backend/systems/news_habit.py`. Everybody from 13 reads the news once a day as an activity: the newspaper, else a phone or computer. What they have read, watched or heard is what they can talk about and what may worry them.

## Larger decisions

`backend/systems/pending_choices.py`, numbers in `choice_rules`. Up to 3 per character from 13, shown under Plans, Choices. Each starts at 0; together at most 100.

- **New ones:** suggested in a conversation, or thought up by the AI at the weekly look when there is room. With the list full, the one at the bottom makes way.
- **Others' opinions:** `support` or `against`, more from someone they think well of.
- **Researching online:** one of them at random; the AI writes pros and cons, and by chance it goes up (`research_lift`) or stays.
- **Weekly:** one throw of 0-100. A score of 30 is a 30% chance that they go ahead with it. A job decision starts a job search, a purchase, home or trip becomes a household plan, a project is started; anything else becomes something they mean to do.
