"""
systems/action_registry.py

Single source of truth for legal action types — what handler routes them
(action_router.py::route_action), what kind of thing they target, and a
short doc string. Replaces systems/action_validator.py's separately-
maintained VALID_ACTIONS set, which had drifted from action_router.py's
actual dispatch chain: several action types were fully routed (a working
_route_*() handler, dispatched from route_action()) and even offered by
brain/context_builder.py::build_available_actions(), but silently rejected
by validate_type() because nobody had added the string to VALID_ACTIONS —
a live character could see the action offered, choose it, and have it
bounce with zero explanation. audit() below is the tool for catching this
class of bug again in the future.

target values (drives brain/action_resolver.py's Round 6 candidate-pool
selection):
  none              — no target needed (e.g. wait, hire_service, leave_note)
  character         — world["characters"] id
  prop              — world["props"] id
  prop_or_character — either (e.g. interact can target a prop; a few
                       actions accept whichever the model names)
  item              — an inventory/held/worn item id
  building          — world["buildings"] id
  wall              — a wall id (systems/walls.py)
  incident          — world["incidents"] id (call_911)
  proposal          — a proposals.py proposal id
  device            — a placed_items id (snoopable devices, computer/phone)
  any               — target shape not yet pinned down precisely; refined
                       as brain/action_resolver.py (Round 6) actually needs it
"""

ACTION_SPECS = {
    # ---- movement / core ----------------------------------------------
    "move":       {"group": "core", "target": "prop_or_character", "doc": "Walk toward a person or prop."},
    "jog_to":     {"group": "core", "target": "prop_or_character", "doc": "Jog toward a person or prop -- faster than walking, use when in a hurry (running late, urgent need)."},
    "sneak_to":   {"group": "core", "target": "prop_or_character", "doc": "Move toward a person or prop slowly and carefully, trying not to be noticed -- e.g. slipping out at night, avoiding someone without confronting them."},
    "speak":      {"group": "core", "target": "character", "doc": "Say something (use the `say` field)."},
    "interact":   {"group": "core", "target": "prop", "doc": "Use/interact with a prop."},
    "wait":       {"group": "core", "target": "none", "doc": "Do nothing this turn. Optionally set waiting_for: {kind: person|business|delivery, ref} if you're blocked on something specific rather than just idling -- arms a patience timer that nudges a follow-up once it runs out."},
    "eat":        {"group": "core", "target": "any", "doc": "Eat available food."},
    "sleep":      {"group": "core", "target": "none", "doc": "Go to sleep."},
    "work":       {"group": "core", "target": "none", "doc": "Work your job."},
    "socialize":  {"group": "core", "target": "character", "doc": "Casually socialize."},
    "want_to_buy":        {"group": "core", "target": "none", "detail": "about", "doc": "Put something on your shopping list -- what, and why you need it. You get everything on it on your next shopping trip, or order it all online."},
    "raise_life_plan":    {"group": "core", "target": "none", "detail": "about", "doc": "Suggest a long-term plan for the household, in your own words: a vacation or camping trip, starting a business, moving, renovating or adding a room or porch, another car / an RV / a trailer, college for a child."},
    "research_life_plan": {"group": "core", "target": "none", "detail": "about", "doc": "Spend a while on the computer or your phone working out what one of the household's plans would cost (say which)."},
    "update_life_plan":   {"group": "core", "target": "none", "detail": "about", "doc": "Change one of the household's plans: drop it, or say what's changed (cheaper, more nights, a different car)."},
    "book_advisor":       {"group": "core", "target": "none", "detail": "about", "doc": "Call the financial advisor at the accounting firm ($150) about a plan, or about the household budget."},
    "formal_suggestion":  {"group": "core", "target": "none", "detail": "about", "doc": "Put a question to the household for a vote at a set time, in your own words: how to pay for a plan, a new budget (how much to save, how careful to be with money), or anything you decide together."},
    "cast_vote":          {"group": "core", "target": "none", "detail": "about", "doc": "Vote in the household meeting: say which choice you pick."},
    "consume":    {"group": "core", "target": "item", "doc": "Drink, smoke or take something you're carrying -- a beer, wine, a cigarette, a joint, pills, a line. Alcohol 21+, the rest 18+."},
    "visit_place": {"group": "core", "target": "venue", "detail": "what", "doc": "Walk to a place in TOWN, outside your home (a shop, the hospital, the post office, the park, someone selling in the park) and go in for what you want there -- for a room at home, use move -- name the service or product in detail. An alternative to leaving town."},

    # ---- examine / search / carry / clean — routed, previously never
    # registered (confirmed via direct audit: route_action() dispatches
    # all four, but build_available_actions() doesn't offer them yet —
    # gating added in this round, see context_builder.py) -------------
    "examine":    {"group": "core", "target": "prop_or_character", "doc": "Take a closer look at something."},
    "search":     {"group": "core", "target": "prop", "detail": "query", "doc": "Search a prop/container for something specific."},
    "carry":      {"group": "core", "target": "prop", "doc": "Pick up and carry a prop."},
    "clean":      {"group": "core", "target": "prop", "doc": "Clean a prop."},
    "look_around": {"group": "core", "target": "none", "doc": "Take real stock of your surroundings -- walls, devices, proposals, worn/held items, anything else not already described. The result stays available until you look_around again."},
    "focus":      {"group": "core", "target": "any", "doc": "Zero in on one specific thing you already know about (from look_around, or anything named nearby) for a fuller description of just that one thing."},
    "list_available_actions": {"group": "core", "target": "none", "doc": "See everything else you can currently do -- phone/computer, chores, proposals, exercise, and anything tied to a specific nearby prop or appliance -- organized by category and by what's actually here. The result stays available until you call it again."},

    # ---- describe (Round 8) — costs no in-world time, only yields more
    # description. target_description omitted -> describes the room by
    # default (see brain/describe_registry.py). "detail" carries the
    # aspect (e.g. "personality", "relationship", "contents", "inventory")
    # — deliberately its own "aspect" field, not "reason", since the
    # adapter always fills "reason" with the narration snippet and the
    # two must not collide.
    "describe":   {"group": "core", "target": "any", "detail": "aspect",
                   "doc": "Look closer / ask for more detail (person, prop, room, yourself, your activity) — no target for the room."},

    # ---- recall (Round 9) — costs no in-world time, pulls up a memory.
    # target deliberately "none": unlike every other target-bearing action,
    # an unresolvable target_description here must NOT fail the action —
    # it should fall back to a raw-text memory search instead of staging a
    # "nothing matches" retry. _route_recall does its own best-effort
    # character-name resolution internally (see action_router.py) rather
    # than going through action_resolver.resolve_and_apply()'s normal
    # resolve-or-fail path.
    "recall":     {"group": "core", "target": "none",
                   "doc": "Pull up a memory — no target for your last thought/intention, or describe what you're trying to remember."},

    # ---- phone / device -------------------------------------------------
    "call":              {"group": "phone", "target": "character", "doc": "Alias for phone_check."},
    "text":              {"group": "phone", "target": "character", "doc": "Alias for phone_check."},
    "phone_call":        {"group": "phone", "target": "character", "doc": "Call a known contact."},
    "phone_answer":      {"group": "phone", "target": "none", "doc": "Answer an incoming call."},
    "phone_send_text":   {"group": "phone", "target": "character", "detail": "message", "doc": "Text a known contact."},
    "phone_check":       {"group": "phone", "target": "none", "doc": "Check your phone."},
    "phone_read_text":   {"group": "phone", "target": "none", "doc": "Read a text you received."},
    "retrieve_phone":    {"group": "phone", "target": "none", "doc": "Go get your phone from where you left it."},
    "charge":            {"group": "phone", "target": "prop", "doc": "Charge a device at an outlet."},
    "browse_news":       {"group": "phone", "target": "none", "doc": "Check the news on your phone -- picks a fresh recent headline every few minutes for as long as you keep at it."},
    "set_phone_alarm_clock": {"group": "phone", "target": "none", "detail": "time", "doc": "Set a daily alarm on your phone for a specific time (24-hour \"HH:MM\", e.g. \"07:00\") so you wake yourself even if still asleep -- the only way to reliably defend a scheduled commitment (like work) from oversleeping, since sleep duration is otherwise driven purely by how tired you are, not by the clock."},
    "contact_business":  {"group": "phone", "target": "any", "detail": "reason", "doc": "Call or message a business's customer support -- deliveries, complaints, general questions. Target a company_templates key. If they're unreachable (closed, or you're an online-only business's caller and it happened to skip straight to email), your message lands in their inbox and they call/email you back later, during their business hours -- you won't get an answer right away."},
    "book_appointment":  {"group": "phone", "target": "any", "detail": "reason", "doc": "Call a service business (doctor, lawyer, therapist, ...) to book an appointment. Target a company_templates key, and state your reason -- ideally one of that business's reason_options. Only resolves to a confirmed appointment if you call during their phone hours; otherwise it's left as a request for them to get back to you."},

    # ---- computer / online actions --------------------------------------
    "computer_social_media":     {"group": "computer", "target": "none", "doc": "Catch up on Facetube -- what friends and family have posted."},
    "computer_videos":           {"group": "computer", "target": "none", "detail": "topic", "doc": "Watch videos on ClipTube (detail: about what)."},
    "computer_game":             {"group": "computer", "target": "none", "detail": "game", "doc": "Play a computer game (say which in detail) -- at the home computer, about an hour."},
    "computer_browse_web":       {"group": "computer", "target": "none", "doc": "Surf the web -- click around wherever the links take you."},
    "computer_search_web":       {"group": "computer", "target": "none", "detail": "query", "doc": "Search the web for something specific (put what in detail): a how-to, a recipe, a product, a place, a person, a health question, homework, a job."},
    "computer_download_media":   {"group": "computer", "target": "none", "detail": "what", "doc": "Download a song, album, film, show, game or e-book (say which) -- buy it, or pirate it."},
    "computer_ai_generation":    {"group": "computer", "target": "none", "detail": "prompt", "doc": "Have an AI generate something (detail: what -- an image, a song, a story, a video, homework)."},
    "computer_stream":           {"group": "computer", "target": "none", "detail": "platform", "doc": "Stream or post on ClipTube (videos, live streams) or TickTack (short clips); detail: the platform and what you show (gaming, talking, a dance...)."},
    "computer_debate":           {"group": "computer", "target": "none", "detail": "topic", "doc": "Argue about politics or society with strangers on XTwat (detail: the topic)."},
    "file_taxes":                {"group": "computer", "target": "none", "doc": "Send in your tax return, due 15 April: your deductions, and what you get back."},
    "computer_wiki_research":    {"group": "computer", "target": "none", "doc": "Look something up."},
    "computer_news":             {"group": "computer", "target": "none", "doc": "Catch up on the news."},
    "computer_window_shopping":  {"group": "computer", "target": "none", "doc": "Browse shops online."},
    "computer_dating":           {"group": "computer", "target": "none", "doc": "Use a dating app/site."},
    "computer_job_search":       {"group": "computer", "target": "none", "doc": "Search job listings."},
    "computer_apply_for_job":    {"group": "computer", "target": "any", "doc": "Apply for a job listing."},
    "write_refine_resume":       {"group": "computer", "target": "none", "doc": "Spend 10-30 minutes writing or polishing your resume. Each session raises how likely your next job applications are to land an interview."},
    "computer_send_email":       {"group": "computer", "target": "character", "detail": "message", "doc": "Email a known contact."},
    "computer_respond_email":    {"group": "computer", "target": "character", "detail": "message", "doc": "Reply to an email."},
    "computer_check_email":      {"group": "computer", "target": "none", "doc": "Check your email."},
    "browse_second_hand_marketplace": {"group": "computer", "target": "none", "doc": "Browse the second-hand marketplace for used furniture other sims are selling."},
    "sell_prop_item_second_hand":     {"group": "computer", "target": "any", "doc": "List one of your own household's furniture props for sale on the second-hand marketplace."},
    "buy_prop_item_second_hand":      {"group": "computer", "target": "any", "doc": "Buy a listed item from the second-hand marketplace."},
    "estimate_avg_sell_value":        {"group": "computer", "target": "any", "doc": "Get an estimated resale value for a piece of furniture before listing it."},
    "ask_for_number":                 {"group": "social", "target": "character", "detail": "whose", "doc": "Ask someone for a phone number: theirs (leave detail empty), someone else's (detail: the name), or a dealer's (detail: someone who sells). They decide whether to give it."},
    "call_dealer":                    {"group": "phone", "target": "any", "detail": "what", "doc": "Call a dealer you have a number for (target: their name; detail: what you want). Cash up front; they meet you within the hour."},
    "browse_darknet_market":          {"group": "computer", "target": "none", "doc": "Browse the darknet marketplace -- drugs, stolen data, fake IDs, counterfeit money, and hired-service listings."},
    "order_darknet_listing":          {"group": "computer", "target": "any", "doc": "Order a darknet listing. Targeted categories (hitman/PI services) also need a target character."},
    "write_diary":                    {"group": "leisure", "target": "none", "doc": "Write a real entry in your diary, reflecting on your day. Requires owning a diary."},
    "sing_karaoke":                   {"group": "leisure", "target": "none", "doc": "Sing karaoke -- a real skill check (systems/abilities.py's singing ability); anyone else present is a real audience who may or may not be impressed.",
        "skill_check": {"requiresSkill": True, "skill": "singing", "minProficiencyLevel": None, "baseDifficulty": 35, "competitive": True, "targetBaseDifficulty": 50}},
    # Stock trading — routed (action_router.py lines ~2542-2599) but never
    # offered/validated before this round.
    "computer_list_stocks":         {"group": "computer", "target": "none", "doc": "See available stocks and prices."},
    "computer_buy_stock":           {"group": "computer", "target": "any", "doc": "Buy shares of a stock."},
    "computer_sell_stock":          {"group": "computer", "target": "any", "doc": "Sell shares of a stock you own."},
    "computer_check_stock_value":   {"group": "computer", "target": "any", "doc": "Check the value of your stock holdings."},
    # Ordering — same gap.
    "computer_order_item":          {"group": "computer", "target": "any", "doc": "Order an item for delivery -- or everything on your shopping list at once, with \"shopping list\" as the target."},
    "computer_order_service":       {"group": "computer", "target": "any", "doc": "Order a service."},

    # ---- social events / hobby sessions (backed by systems/
    # social_projects.py's SocialProject model) — routed but never
    # offered/validated before this round -----
    "social_browse_events":   {"group": "social_event", "target": "none", "doc": "Browse social media/your phone for upcoming public events (dinners, parties, trips, ...)."},
    "social_event_rsvp":      {"group": "social_event", "target": "any", "doc": "RSVP to an event you've heard about (event_id, response: accepted|declined|considering)."},
    "social_event_comment":   {"group": "social_event", "target": "any", "doc": "Comment on an event (event_id, text)."},
    "social_event_attend":    {"group": "social_event", "target": "any", "doc": "Go attend an event you're RSVP'd to (event_id) -- you'll actually leave for its real duration."},
    "social_event_plan":      {"group": "social_event", "target": "none", "doc": "Plan/host a new event -- it becomes real immediately (you're the organizer); people you invite RSVP independently."},
    "organize_hobby_session": {"group": "social_event", "target": "any", "doc": "Organize a group hobby session."},
    "plan_hobby_session":     {"group": "social_event", "target": "any", "doc": "Plan a future hobby session."},

    # ---- item / stack management -----------------------------------------
    "add_to_stack":     {"group": "item", "target": "item", "doc": "Add a held item to your stack."},
    "put_down_stack":   {"group": "item", "target": "none", "doc": "Set down your whole stack."},
    "search_stack":     {"group": "item", "target": "none", "doc": "Look through what's in your stack."},
    "take_from_stack":  {"group": "item", "target": "item", "doc": "Take one item out of your stack."},
    "pocket_item":      {"group": "item", "target": "item", "doc": "Put your held item away."},
    "wear":             {"group": "item", "target": "item", "doc": "Put on a wearable item."},
    "issue_ultimatum":  {"group": "social", "target": "person", "detail": "about", "doc": "Give someone an ultimatum -- no agreement needed, it counts once they've heard it: what they must do; how many times; by when (optional); or what you'll take away or impose. E.g. 'clean your room; 3 times; by Sunday; or no TV for a week' / 'apologise to your sister or I'm taking back the jacket I lent you' / 'stop smoking; this week; or you're grounded'."},
    "respond_to_ultimatum": {"group": "social", "target": "person", "detail": "about", "doc": "Answer an ultimatum you were given: comply (you'll do it -- it goes on your to-do list) or defy."},
    "withdraw_ultimatum": {"group": "social", "target": "person", "detail": "about", "doc": "Drop an ultimatum you gave."},
    "enforce_ultimatum": {"group": "social", "target": "person", "detail": "about", "doc": "Call an ultimatum you gave as failed and put the consequence in effect now."},
    "lock_storage":     {"group": "item", "target": "prop", "doc": "Lock a wardrobe, chest or safe you have the key or the code to."},
    "unlock_storage":   {"group": "item", "target": "prop", "doc": "Unlock a wardrobe, chest or safe you have the key or the code to."},
    "fit_lock":         {"group": "item", "target": "prop", "detail": "about", "doc": "Fit a lock to your own wardrobe or chest: a key lock, or say 'combination' for a code."},
    "give_access":      {"group": "social", "target": "person", "detail": "about", "doc": "Let someone into your locked storage (say which: 'my safe', 'my wardrobe'): a key, or the combination."},
    "revoke_access":    {"group": "social", "target": "person", "detail": "about", "doc": "Take someone's access away: your key back, or change the combination so they can't get in."},
    "change_combination": {"group": "item", "target": "prop", "doc": "Set a new combination on your safe (only those you've given access are told it)."},
    "change_outfit":    {"group": "item", "target": "none", "detail": "about", "doc": "Change into another outfit from your closet (at home, in your room): A, B or C when you've been given outfits to choose from, or say what you want to wear (something smart, comfy, for the gym...)."},
    "undress":          {"group": "item", "target": "item", "doc": "Take off a worn item."},
    "wield_item":       {"group": "item", "target": "item", "doc": "Ready a weapon-capable item in hand."},
    "trash":            {"group": "item", "target": "prop", "doc": "Throw a prop away."},
    "destroy":          {"group": "item", "target": "prop", "doc": "Destroy a prop (a real offense — reported)."},
    "read_newspaper":   {"group": "item", "target": "none", "doc": "Read a physical newspaper you're carrying -- picks a fresh recent headline every few minutes for as long as you keep at it."},

    # ---- movable props / assembly / walls ---------------------------------
    "drag_prop":       {"group": "prop", "target": "prop", "doc": "Drag a movable prop."},
    "push_prop":       {"group": "prop", "target": "prop", "doc": "Help push a prop someone else is dragging."},
    "let_go_prop":     {"group": "prop", "target": "none", "doc": "Let go of the prop you're moving."},
    "assemble_prop":   {"group": "prop", "target": "item", "doc": "Assemble a prop from a box in your inventory."},
    "assemble_tile":   {"group": "prop", "target": "item", "doc": "Place flooring/wall tiles from a box."},
    "build_wall":      {"group": "prop", "target": "any", "doc": "Build a wall."},
    "remove_wall":     {"group": "prop", "target": "wall", "doc": "Remove a wall."},
    "paint_wall":      {"group": "prop", "target": "wall", "detail": "item", "doc": "Paint a wall using a paint bucket you're carrying."},
    "hire_service":    {"group": "prop", "target": "none", "doc": "Hire an outside service (repair, cleaning, ...)."},
    "order_taxi_by_phone_call": {"group": "social", "target": "none", "doc": "Call a taxi company to send a car to your current location (optional destination)."},
    "order_taxi_by_phone_app":  {"group": "social", "target": "none", "doc": "Order a taxi through a rideshare app on your smartphone."},
    "order_taxi":      {"group": "household", "target": "none", "doc": "Order a taxi, walk to the pickup spot, and wait for it to arrive -- uses order_taxi_by_phone_call/order_taxi_by_phone_app internally."},

    # ---- posture ------------------------------------------------------
    "sit_down":            {"group": "posture", "target": "prop", "doc": "Sit down -- on a chair/sofa/bench you name, or the nearest free seat to whatever you name (or near you, with no target). You stay seated through whatever you do next from there (talk, read, use your phone) until you stand up or walk off."},
    "sit_and_relax":       {"group": "posture", "target": "prop", "doc": "Sit down and unwind by something -- the TV, a window, the fireplace, the radio: takes the nearest free seat in view of it, facing it."},
    "stand_up":            {"group": "posture", "target": "none", "doc": "Get back on your feet."},
    "lie_down":            {"group": "posture", "target": "prop", "doc": "Lie down on a sleepable prop."},
    "lean_against_wall":   {"group": "posture", "target": "wall", "doc": "Lean against a nearby wall."},
    "push_off_wall":       {"group": "posture", "target": "none", "doc": "Stop leaning against the wall."},

    # ---- household waits ------------------------------------------------
    "start_microwave":         {"group": "household", "target": "prop", "doc": "Start the microwave."},
    "take_out_of_microwave":   {"group": "household", "target": "none", "doc": "Take your food out of the microwave."},
    "do_laundry_fill":         {"group": "household", "target": "prop", "doc": "Load the washer."},

    # ---- proposals / negotiation ------------------------------------------
    "propose_chore":          {"group": "proposal", "target": "character", "doc": "Propose a shared chore."},
    "respond_chore":          {"group": "proposal", "target": "proposal", "doc": "Respond to a pending chore proposal."},
    "advance_chore_round":    {"group": "proposal", "target": "proposal", "doc": "Push a stalled chore negotiation forward."},
    "propose_recurring":      {"group": "proposal", "target": "character", "doc": "Offer to make a just-finished chore a standing arrangement."},
    "propose_social":         {"group": "proposal", "target": "character", "doc": "Propose a social plan."},
    "respond_social":         {"group": "proposal", "target": "proposal", "doc": "Respond to a pending social proposal."},
    "advance_social_round":   {"group": "proposal", "target": "proposal", "doc": "Push a stalled social negotiation forward."},
    "propose_rule":           {"group": "proposal", "target": "none", "doc": "Set a standing household rule."},
    "add_rule_exception":     {"group": "proposal", "target": "any", "doc": "Grant a one-off exception to a rule."},
    "propose_request":        {"group": "proposal", "target": "character", "doc": "Ask someone for something specific."},
    "respond_request":        {"group": "proposal", "target": "proposal", "doc": "Respond to a pending request."},
    "advance_request_round":  {"group": "proposal", "target": "proposal", "doc": "Push a stalled request negotiation forward."},
    "propose_romantic":       {"group": "proposal", "target": "character", "doc": "Ask someone out or confess feelings."},
    "respond_romantic":       {"group": "proposal", "target": "proposal", "doc": "Respond to a pending romantic proposal."},
    "propose_item_loan":      {"group": "proposal", "target": "character", "detail": "item_id", "doc": "Ask to borrow one of someone's items for a while (duration_days, default 7). Ownership doesn't change -- it's returned automatically when due."},
    "respond_item_loan":      {"group": "proposal", "target": "proposal", "doc": "Respond to a pending item-loan request."},
    "advance_item_loan_round": {"group": "proposal", "target": "proposal", "doc": "Push a stalled item-loan negotiation forward."},
    "propose_trade":          {"group": "proposal", "target": "character", "detail": "terms", "doc": "Offer someone a deal, in your own words: what you'd give and what you want back -- money, something you carry, treating them to something (you pay for both of you: dinner, a film, a coffee, something at a place in town), a favor you'd do with them, or telling them what you know about someone. Treats and favors get a time in both your calendars."},
    "respond_trade":          {"group": "proposal", "target": "proposal", "detail": "response", "doc": "Answer an offered deal: accept, decline, or say what you'd want instead (a counter-offer)."},
    "propose_item_sale":      {"group": "proposal", "target": "character", "detail": "item_id", "doc": "Ask if someone will sell an item of theirs -- offer_price (omit to invite their asking price) and/or offer_item_id to propose a trade instead of/alongside cash."},
    "respond_item_sale":      {"group": "proposal", "target": "proposal", "doc": "Respond to a pending item-sale/trade offer."},
    "advance_item_sale_round": {"group": "proposal", "target": "proposal", "doc": "Push a stalled item-sale/trade negotiation forward."},

    # ---- romances (systems/romances.py): the couple's record -------------------------------------------------------
    "ask_out":              {"group": "core", "target": "character", "detail": "about", "doc": "Ask someone out on a date (and where, if you have an idea)."},
    "answer_romance":       {"group": "core", "target": "none", "detail": "about", "doc": "Answer yes or no to what your date or partner just asked of you (a date, a proposal, getting back together, more commitment)."},
    "define_relationship":  {"group": "core", "target": "character", "detail": "about", "doc": "Say what you want the two of you to be: exclusive, open, just having fun, serious -- in your own words."},
    "propose_marriage":     {"group": "core", "target": "character", "detail": "about", "doc": "Ask your partner to marry you."},
    "ask_for_commitment":   {"group": "core", "target": "character", "detail": "about", "doc": "Ask your partner to show more commitment, and how (move in, meet your family, stop seeing an ex...)."},
    "confess_affair":       {"group": "core", "target": "character", "detail": "about", "doc": "Tell your partner about an affair you've kept from them."},
    "file_for_divorce":     {"group": "core", "target": "character", "detail": "about", "doc": "File for divorce from your spouse (and why)."},
    "get_back_together":    {"group": "core", "target": "character", "detail": "about", "doc": "Ask an ex to get back together."},
    "end_fling":            {"group": "core", "target": "character", "detail": "about", "doc": "End a fling or a short romance (and why)."},
    # ---- projects (systems/projects.py): anything done together, or alone, that recurs or needs following up ----
    "start_project":        {"group": "core", "target": "none", "detail": "about", "doc": "Start a project of your own: in your own words, what you mean to do (a film, a band, a garden, a weekly game night, a school assignment, something at work), how often or by when, and who you'd like to do it with."},
    "invite_to_project":    {"group": "core", "target": "character", "detail": "about", "doc": "Ask someone to join one of your projects (say which)."},
    "join_project":         {"group": "core", "target": "none", "detail": "about", "doc": "Say yes to joining a project you were asked to join (say which)."},
    "decline_project":      {"group": "core", "target": "none", "detail": "about", "doc": "Say no to joining a project you were asked to join."},
    "leave_project":        {"group": "core", "target": "none", "detail": "about", "doc": "Leave one of your projects (which, and why)."},
    "go_solo":              {"group": "core", "target": "none", "detail": "about", "doc": "Do your project on your own instead of waiting for someone to join."},
    "plan_project":         {"group": "core", "target": "none", "detail": "about", "doc": "The plan for a project you lead, in your own words: how often you meet (or the deadline), who does what, the first things to do. Someone else's plan change goes to a vote."},
    "add_project_task":     {"group": "core", "target": "character", "detail": "about", "doc": "A task for one of your projects (the project and the task; target who should do it, or nobody for anyone). From someone other than the leader it goes to a vote."},
    "take_project_task":    {"group": "core", "target": "none", "detail": "about", "doc": "Take one of a project's open tasks (say which)."},
    "finish_project_task":  {"group": "core", "target": "none", "detail": "about", "doc": "Say you've finished one of your project tasks (which)."},
    "project_vote":         {"group": "core", "target": "none", "detail": "about", "doc": "Vote yes or no on what's up for a vote in one of your projects."},
    "report_blocker":       {"group": "core", "target": "none", "detail": "about", "doc": "Say what's holding you (or the whole project) up in one of your projects."},
    "clear_blocker":        {"group": "core", "target": "none", "detail": "about", "doc": "Say something that held a project up is sorted."},
    "call_project_meeting": {"group": "core", "target": "none", "detail": "about", "doc": "Call a meeting of one of your projects (and what about): booked for when everyone's free."},
    "put_money_in_project": {"group": "core", "target": "none", "detail": "about", "doc": "Put money into one of your projects (how much, which)."},
    "spend_project_money":  {"group": "core", "target": "none", "detail": "about", "doc": "Spend money on one of your projects (how much, on what)."},
    "project_earnings":     {"group": "core", "target": "none", "detail": "about", "doc": "Note money one of your projects brought in (how much, from what)."},
    "set_project_state":    {"group": "core", "target": "none", "detail": "about", "doc": "For a project you lead: put it on hold (and who or what you're waiting for), resume it, or end it. Anyone else asking to end it starts a vote."},
    "approve_project":      {"group": "core", "target": "none", "detail": "about", "doc": "Say yes or no to what your child asked to do for their project."},
    # ---- social projects (see systems/social_projects.py) -----------------
    "propose_project":         {"group": "proposal", "target": "none", "doc": "Propose a shared undertaking (a dinner, trip, club, household project, ...) to one or more people. Fields: recipients (list of character ids), project_type, title, description, objectives (list of {title, required}), tasks (list of {title, required, completion_action_type -- a real action_type that would count as doing this task, if there's an obvious one}). Only becomes a real project once at least one recipient accepts -- proposing it doesn't commit anyone."},
    "respond_project":         {"group": "proposal", "target": "proposal", "doc": "Accept or decline a pending project invitation (proposal_id, response: accepted|declined)."},
    "assign_project_task":     {"group": "proposal", "target": "character", "detail": "task_id", "doc": "Assign one of your project's open tasks to someone (including yourself). Only makes sense for a project you organize or already have a role in."},
    "complete_project_task":   {"group": "proposal", "target": "proposal", "doc": "Mark one of your own assigned project tasks done (task_id). Only offered for tasks with no better, action-linked way to detect completion automatically -- use it honestly."},
    "withdraw_from_project":   {"group": "proposal", "target": "proposal", "doc": "Leave a project you're participating in (project_id). Participation was never a permanent commitment."},

    # ---- social media -------------------------------------------------------
    "post_social_media":       {"group": "social", "target": "none", "doc": "Post to social media (text; media_description optional -- a photo/video isn't actually captured, just described). If the post repeats an unverified claim or piece of gossip about someone else rather than reporting something you directly know, include \"rumor\" in tags -- this is what lets other characters' reactions (and the subject's own) treat it as a rumor rather than a confirmed fact."},
    "like_social_post":        {"group": "social", "target": "any", "doc": "Like a social media post (post_id)."},
    "unlike_social_post":      {"group": "social", "target": "any", "doc": "Remove your like from a social media post (post_id)."},
    "comment_on_social_post":  {"group": "social", "target": "any", "doc": "Comment on a social media post (post_id, text)."},

    # ---- lies / social contract -------------------------------------------
    "give_excuse":         {"group": "social", "target": "character", "doc": "Give someone an excuse."},
    "leave_note":          {"group": "social", "target": "none", "doc": "Leave a note explaining where you are."},
    "announce_departure":  {"group": "social", "target": "any", "doc": "Tell someone you're heading out."},
    "check_device":        {"group": "social", "target": "device", "doc": "Check a suspicious unattended phone."},
    "check_computer_history": {"group": "social", "target": "none", "doc": "Check the household computer's recent activity history."},
    "answer_about_pattern": {"group": "social", "target": "character", "detail": "activity", "doc": "Answer someone who asked why you do something they've noticed a pattern in (activity, answer text) -- you can answer honestly or not."},
    "form_theory":         {"group": "social", "target": "any", "doc": "Voice a theory about what's going on."},
    "make_argument":       {"group": "social", "target": "character", "detail": "topic", "doc": "Argue your side of a topic you disagree with someone about -- counters their last point, or raises a new one for your own stance. Only offered when there's a real disagreement live (see the values/opinions section of your context). Whoever's listening forms their own reaction based on their own values, not yours."},
    "leave_conversation":  {"group": "social", "target": "none", "doc": "Deliberately end the conversation you're currently in and disengage -- for walking away from an argument or an accusation instead of continuing it. Only offered while you're actually in an active conversation."},
  "dismiss_conversation": {"group": "social", "target": "none", "doc": "Dismiss/end the conversation you're currently in, optionally with an excuse or a suggestion to talk later or via another medium. Only offered while you're actually in an active conversation."},

    # ---- touch --------------------------------------------------------
    "hug":            {"group": "touch", "target": "character", "doc": "Propose a hug."},
    "kiss":           {"group": "touch", "target": "character", "doc": "Propose a kiss."},
    "kiss_peck":      {"group": "touch", "target": "character", "doc": "Propose a quick kiss."},
    "kiss_deep":      {"group": "touch", "target": "character", "doc": "Propose a deep kiss."},
    "cuddle":         {"group": "touch", "target": "character", "doc": "Propose cuddling."},
    "hold_hands":     {"group": "touch", "target": "character", "doc": "Propose holding hands."},
    "handshake":      {"group": "touch", "target": "character", "doc": "Offer a handshake."},
    "high_five":      {"group": "touch", "target": "character", "doc": "Offer a high five."},
    "respond_touch":  {"group": "touch", "target": "character", "doc": "Respond to a pending touch proposal."},

    # ---- hostile / defensive -------------------------------------------
    "confront":         {"group": "hostile", "target": "character", "doc": "Take a problem up with someone (it needn't be aggressive: a request, a complaint, a negotiation). Optional fields: \"issue\" (the problem, a few words), \"confrontation_type\" (provocation | bullying | ridicule | criticism | behavioural_request | expectations_dispute | power_play | negotiation | contract_proposal | defence), \"desired_outcome\". Then say it -- your speech is the confrontation."},
    "announce_leaving": {"group": "hostile", "target": "none", "doc": "Tell the household you're leaving because of how things are with someone you live with -- in 2 or 3 days, not on the spot. Fields: \"about\" (their name), \"days\" (2 or 3), \"purpose\" (time_away -- to come back and try again -- or moving_out), \"reason\". Say it too."},
    "call_off_leaving": {"group": "hostile", "target": "none", "doc": "You've announced you're leaving, and changed your mind: you're staying. Field: \"about\" (their name), \"reason\"."},
    "call_911":         {"group": "hostile", "target": "incident", "doc": "Call emergency services about an incident."},
    "call_parent":      {"group": "hostile", "target": "character", "doc": "Call a minor offender's parent instead of 911."},

    # ---- medical (systems/health.py's per-bodypart damage rework) ------
    "administer_first_aid": {"group": "medical", "target": "character", "doc": "Apply first aid to a damaged body part -- your own or someone nearby's. Requires a first aid kit or bandages."},
    "grab_offensive":   {"group": "hostile", "target": "character", "doc": "Grab at someone aggressively."},
    "hold":             {"group": "hostile", "target": "character", "doc": "Hold someone down."},
    "punch":            {"group": "hostile", "target": "character", "doc": "Punch someone."},
    "kick":             {"group": "hostile", "target": "character", "doc": "Kick someone."},
    "shove":            {"group": "hostile", "target": "character", "doc": "Shove someone."},
    "threaten":         {"group": "hostile", "target": "character", "doc": "Threaten someone."},
    "stab":             {"group": "hostile", "target": "character", "doc": "Stab someone (requires a sharp weapon in hand)."},
    "knock":            {"group": "hostile", "target": "character", "doc": "Strike someone (requires a blunt weapon in hand)."},
    "wake_up":          {"group": "core", "target": "character", "doc": "Wake someone who is asleep -- ONLY if it can't wait: an emergency, a small child needing their parent, or they'll be late for work/school. Field \"reason\": why. Anything else waits till they're up."},
    "ring_doorbell":    {"group": "core", "target": "character", "doc": "Ring the doorbell to get a household's attention -- carries well, even likely to wake someone asleep."},
    "knock_on_door":    {"group": "core", "target": "character", "doc": "Knock on someone's door -- quieter than a doorbell, easy to miss if they're asleep, showering, or have music on."},
    "lock_door":        {"group": "core", "target": "none", "doc": "Lock your home's door(s)."},
    "play_video_game":  {"group": "leisure", "target": "prop", "detail": "what", "doc": "Play a game on the games console (it uses its TV): name a game or a kind (racing, party game...), and 'with <name>' to ask someone to play too. Someone already playing: join them if there's a free controller."},
    "watch_tv":         {"group": "core", "target": "prop", "detail": "what", "doc": "Sit down where you can actually see it and watch TV -- say what, if you want something in particular: a show, a kind of show (the kids' show, something funny, a documentary), or the game."},
    "watch_movie":      {"group": "leisure", "target": "prop", "detail": "what", "doc": "Put a movie on the TV: a random pick from a top list in a random genre, or name a genre/title if you like. Runs for that movie's runtime (90-120 minutes if unknown). Someone already watching a movie on that TV: sit down and watch it with them."},
    "unlock_door":      {"group": "core", "target": "none", "doc": "Unlock your home's door(s)."},
    "put_away_items":   {"group": "core", "target": "none", "doc": "Put away whatever of the household's is actually lying around the house (see what's lying around) -- your things back with you, other people's back with them. If nothing is lying around there's nothing to do."},
    "shop_online":      {"group": "core", "target": "none", "doc": "Look something up online on your phone or a computer -- a product or a service (field \"search\": what, e.g. \"insurance\", \"internet\", \"laptop\"). You get what's on offer, with prices and who provides it, and can then order a product (computer_order_item) or sign up for a service (subscribe_service, starts right away, paid with the weekly bill)."},
    "spy":              {"group": "core", "target": "character", "doc": "Watch someone from out of sight -- what they do, who they're with, what they say, and maybe their phone code if they unlock it. You must be within a few metres and stay unseen; if they spot you, they'll know."},
    "eavesdrop":        {"group": "core", "target": "character", "doc": "Listen in on someone's conversation without joining it -- from nearby, or through a doorway. You only hear, you don't see."},
    "snoop_phone":      {"group": "core", "target": "character", "doc": "Go through someone's phone that's lying around (theirs, not yours) -- messages, and maybe things they'd rather keep secret. Needs their code, or a lucky guess."},
    "steal_from":       {"group": "hostile", "target": "character", "doc": "Attempt to take money from someone -- pickpocket/snatch quietly, or demand it at knife/gunpoint. A serious crime, real consequences if caught."},
    "dodge":            {"group": "defensive", "target": "none", "doc": "Dodge an incoming attack or struggle free."},
    "block":            {"group": "defensive", "target": "none", "doc": "Block an incoming attack."},
    "turn_and_run":     {"group": "defensive", "target": "none", "doc": "Flee the scene."},
    "wrestle":          {"group": "hostile", "target": "character", "doc": "Try to grapple and hold someone."},
    "release_hold":     {"group": "defensive", "target": "none", "doc": "Let go of whoever you're holding."},

    # ---- baby care (systems/baby.py) — routed but never registered before
    # this round (confirmed via direct audit of action_router.py's dispatch
    # chain: dispatched at lines ~996-1002, absent from both the old
    # VALID_ACTIONS and build_available_actions()) ------------------------
    "breastfeed":            {"group": "child", "target": "character", "doc": "Nurse a baby."},
    "bottle_feed":           {"group": "child", "target": "character", "doc": "Bottle-feed a baby."},
    "hold_baby":             {"group": "child", "target": "character", "doc": "Hold and comfort a baby."},
    "put_baby_in_carriage":  {"group": "child", "target": "character", "detail": "prop_id", "doc": "Put a baby in a pushable carriage."},

    # ---- child care / discipline ------------------------------------------
    "feed_child":          {"group": "child", "target": "character", "doc": "Feed a child who can't feed themselves."},
    "remind_child":        {"group": "child", "target": "character", "doc": "Remind a child to handle a need."},
    "apply_discipline":    {"group": "child", "target": "character", "doc": "Discipline a child."},
    "apply_reward":        {"group": "child", "target": "character", "doc": "Reward a child."},
    "negotiate_contract":  {"group": "child", "target": "character", "doc": "Negotiate a behavior contract with a child."},

    # ---- plants / gardening -----------------------------------------------
    "plant_seed":   {"group": "plant", "target": "prop", "doc": "Plant a seed in an empty pot."},
    "water":        {"group": "plant", "target": "prop", "doc": "Water a plant."},
    "pull_weed":    {"group": "plant", "target": "prop", "doc": "Weed a plant."},
    "harvest":      {"group": "plant", "target": "prop", "doc": "Harvest a mature plant's fruit."},
    "collect":      {"group": "plant", "target": "prop", "doc": "Collect contents from any reachable container."},

    # ---- storage (systems/containers.py) -- generic put/stow/retrieve,
    # not trunk-specific, but this is what a car's trunk actually uses ---
    "put_in_container": {"group": "storage", "target": "prop", "doc": "Put a carried item into any reachable container (a car's trunk, a wardrobe, a chest, ...)."},
    "stow_prop":         {"group": "storage", "target": "prop", "doc": "Pick up a nearby object and store it inside a container (e.g. a car's trunk)."},
    "retrieve_prop":     {"group": "storage", "target": "prop", "doc": "Take a stored object back out of a container and set it down."},

    # ---- chores (systems/chores.py, systems/task_process.py) --------------
    # wash_dishes/load_dishwasher are ordinary ACTIVITIES-dict entries
    # (real anchors -- kitchen_sink/dishwasher), routed the normal way.
    # clean_floors/dust_and_wipe have no single prop to walk to (clean
    # wherever you currently are), so they're scaffolded directly here
    # like jog/sit_ups below rather than going through start_activity().
    "clean_floors":   {"group": "chore", "target": "none", "doc": "Sweep, vacuum, and scrub the floor of the room you're in."},
    "make_drawing":   {"group": "hobby", "target": "none", "doc": "Sit down and draw a quick picture -- produces a real drawing item you can keep, give away, or display."},
    "organize_items": {"group": "household", "target": "none", "detail": "item_ids, tag", "doc": "Put a list of items (documents, or really anything) into a tagged pile at your household -- a real, general-purpose way to keep things organized. Items with the same tag join the same existing pile."},
    "search_documents": {"group": "household", "target": "none", "detail": "category, person_or_company, title, time_period", "doc": "Look for a specific document (any subset of category/person_or_company/title/time_period). If it's really organized into a household pile, you'll be directed straight there; otherwise you'll need a computer, and how organized you are affects your odds of finding it."},
    "renew_insurance": {"group": "finance", "target": "none", "doc": "Renew your current insurance policy for another ~6 months, issuing a fresh policy document."},
    "mail_claim_document": {"group": "finance", "target": "none", "detail": "document_id", "doc": "Mail in a document with a confirmed claim value (a warranty refund, etc.) to actually collect the payout -- prints a fresh copy first if you only have a digital record. Money arrives in your account after a real delivery delay, not instantly."},
    "invoke_contract_clause": {"group": "finance", "target": "none", "detail": "clause_id, effect_type", "doc": "Exercise a real, currently-available optional clause from a contract or a warranty (see your pending clause invocations) -- if it offers more than one remedy, state which one (effect_type) you want."},
    "waive_contract_clause":  {"group": "finance", "target": "none", "detail": "clause_id", "doc": "Deliberately let a currently-available optional clause go unused, clearing it from your pending list without exercising it."},
    "dust_and_wipe":  {"group": "chore", "target": "none", "doc": "Dust and wipe down surfaces in the room you're in."},
    "wash_dishes":       {"group": "chore", "target": "none", "doc": "Wash dishes by hand at the sink."},
    "load_dishwasher":   {"group": "chore", "target": "none", "doc": "Load and run the dishwasher."},
    "water_plants":      {"group": "chore", "target": "none", "doc": "Fill a watering can at a tap and water plants that need it."},
    "weed_plants":       {"group": "chore", "target": "none", "doc": "Pull weeds from plants that need it."},
    "harvest_plants":    {"group": "chore", "target": "none", "doc": "Harvest all plants with ripe produce ready to pick."},
    "redecorate_room":   {"group": "chore", "target": "none", "doc": "Rearrange furniture or add a new decorative piece to freshen up the place."},

    # ---- subscriptions / insurance / mobile data (systems/
    # subscriptions.py, systems/telecom.py) ---------------------------
    "subscribe_service":    {"group": "finance", "target": "none", "doc": "Subscribe your household to a service (home/life insurance, home internet, home security monitoring, or an entertainment subscription)."},
    "cancel_subscription":  {"group": "finance", "target": "none", "doc": "Cancel one of your household's subscriptions."},
    "insure_vehicle":       {"group": "finance", "target": "prop", "doc": "Buy insurance for a specific vehicle."},
    "buy_mobile_data":      {"group": "finance", "target": "none", "doc": "Buy mobile data (GB) for your phone from a telecom provider."},
    "report_id_lost":       {"group": "finance", "target": "none", "doc": "Report your ID card, bank card, or driver's license as lost or stolen."},

    # ---- exercise -----------------------------------------------------
    "jog":            {"group": "exercise", "target": "none", "doc": "Go for a jog."},
    "sit_ups":        {"group": "exercise", "target": "none", "doc": "Do sit-ups."},
    "chin_ups":       {"group": "exercise", "target": "prop", "doc": "Do chin-ups on a bar."},
    "lift_weights":   {"group": "exercise", "target": "prop", "doc": "Lift weights."},
    "practice_juggling": {"group": "exercise", "target": "none", "doc": "Practice juggling -- trains your juggling ability over time; a real skill (systems/abilities.py), not guaranteed to go well until you've built up proficiency.",
        "skill_check": {"requiresSkill": True, "skill": "juggling", "minProficiencyLevel": None, "baseDifficulty": 40, "competitive": False}},

    # ---- music (systems/lt_needs.py's "creative" need) -----------------
    # sing_karaoke already existed further up (real skill-check + audience
    # reactions) but, same class of gap as everything else in this block,
    # was never actually offered in context_builder.py's action_types --
    # fixed there rather than duplicated here.
    "listen_to_music": {"group": "leisure", "target": "prop", "detail": "what", "doc": "Put on music and listen on the stereo or record player -- say what if you like: an artist or a kind of music (jazz, hip hop...). Others in the room hear it too."},
    "play_instrument": {"group": "leisure", "target": "prop", "doc": "Play a piano, keyboard, drum kit, or other instrument you can see."},
    "dance":           {"group": "leisure", "target": "none", "doc": "Dance, just for the fun of it."},

    # ---- childish (context_builder.py gates these to age_group=="child")
    "mimic_adult":  {"group": "child", "target": "character", "doc": "Playfully copy what a nearby adult is doing right now."},
    "play_alone":   {"group": "child", "target": "none", "doc": "Entertain yourself with solo make-believe play."},
    "homework":     {"group": "child", "target": "none", "doc": "Sit down and do schoolwork."},
    "jump_on_bed":  {"group": "child", "target": "prop", "doc": "Jump on a bed -- the kind of thing kids do when no one's telling them not to."},

    # ---- parenting --------------------------------------------------------
    "check_on_kids": {"group": "parenting", "target": "character", "doc": "Check on a dependent child before bed -- settle them if they're still up, tuck them in if they're already down."},
}

# Per the user's explicit ask: rather than hand-writing a fresh is_child (or
# tag/prop-type) check in context_builder.py every time some new action
# turns out to be age-inappropriate -- fragile and easy to miss, confirmed
# live: a kitchen_counter's "prepare_food" anchor interaction slipped past
# the old "cooking" prop-tag check entirely (that check only ever looked at
# stove/oven-tagged props, never actually the interaction itself), letting
# a 5-year-old prepare a meal -- age eligibility is declared ONCE here, as
# a plain minimum age, and read generically by exactly one filter
# (build_available_actions()'s own end-of-function pass, plus the matching
# per-interaction filter over each visible prop's own interactions list)
# instead of scattered per-action-type conditionals. An action/interaction
# not listed here has no minimum age at all.
#
# Two separate namespaces, since they're offered through different
# mechanisms: ACTION_TYPE_MIN_AGE gates whole top-level action_types
# (jog/sit_ups/...); INTERACTION_MIN_AGE gates individual prop anchor
# interactions (cook/prepare_food/...) WITHOUT hiding the whole prop --
# e.g. a child can still use a kitchen counter as a surface even though
# "prepare_food" specifically is filtered off it.
ACTION_TYPE_MIN_AGE = {
    # Relieve Sexual Tension's private activities (simulations/default/behaviour.json): adults only
    "masturbate_private":   18,
    "masturbate_in_bed":    18,
    "masturbate_on_toilet": 18,
    "masturbate_in_shower": 18,
    "masturbate_to_porn":   18,
    "do_homework":          6,
    "work_from_home":       16,
    "work_video_call":      16,
    "work_phone_call":      16,
    "masturbate_to_porn_tv": 18,
    "jog":            13,
    "sit_ups":        13,
    "chin_ups":       13,
    "lift_weights":   13,

    # Per the user's own "bigger overhaul" ask: this dict already generically
    # gates every top-level activity_type (see context_builder.py's own
    # comment on it), it just had only the four exercise entries above
    # populated. Added here rather than inventing a second mechanism.

    # Work/money -- matches systems/jobs.py's own real employment-eligibility
    # floor (age_group != "child" -- i.e. teens 13+ can already work there);
    # gating these activity_types any stricter would contradict that.
    "work_shift":               13,
    "apply_job":                13,
    "look_for_job":             13,
    "use_atm":                  13,
    "go_shopping":              13,
    "buy_food":                 13,
    "convenience_store_checkout": 13,
    "order_taxi":               13,
    "pay_bills":                16,   # a real, unsupervised financial obligation

    # Cooking -- matches the existing INTERACTION_MIN_AGE["cook"]/
    # ["prepare_food"] = 10 below, just at the activity_type level too
    # (cook_recipe/cook_meal don't route through those specific anchor
    # interactions, so they weren't covered by that dict at all).
    "cook_recipe":              10,
    "cook_together":            10,

    # Household chores involving an appliance/hot water/carrying a load --
    # same order of magnitude as INTERACTION_MIN_AGE["use_microwave"] = 8.
    "do_laundry":                8,
    "do_laundry_fill":           8,
    "wash_dishes":               8,
    "load_dishwasher":           8,
    "take_out_trash":            8,

    "shave":                    13,

    # Matches systems/offgrid.py's own existing real age-21 threshold for
    # this exact activity_key on the off-grid trip-summary path -- this is
    # the same activity, just gated the same way on the on-grid path too.
    "drink_alcohol":            21,
    "consume":                  13,   # the item decides the rest (systems/substances.py::too_young_for)
    "have_drink":               21,

    # Violence. Children keep the schoolyard kind (shove, punch, kick, grab,
    # threaten, wrestle) -- hostile_actions.py caps their injuries to minor
    # ones -- but weapons and robbery are not something a young child does.
    # Confirmed: stab/knock were offered to a 5-year-old holding anything sharp.
    # The computer. Until now nothing here was gated: a 5-year-old was offered
    # dating, stock trading and job applications. Looking things up, games and
    # videos stay open; accounts, money and adult services do not.
    "computer_wiki_research":    7,
    "computer_check_email":      9,
    "computer_send_email":       9,
    "computer_respond_email":    9,
    "computer_news":            10,
    "computer_social_media":    13,
    "file_taxes":               16,
    "computer_window_shopping": 13,
    "computer_order_item":      13,
    "computer_order_service":   13,
    "computer_job_search":      14,
    "computer_apply_for_job":   14,
    "computer_list_stocks":     18,
    "computer_check_stock_value": 18,
    "computer_buy_stock":       18,
    "computer_sell_stock":      18,
    "computer_dating":          18,

    "stab":                     14,
    "knock":                    14,
    "wield_item":               13,
    "steal_from":               10,
}

INTERACTION_MIN_AGE = {
    "cook":            10,
    "prepare_food":    10,
    "use_microwave":    8,
    "start_microwave":  8,
}


def audit(available_action_types=None, router_dispatched_types=None):
    """Cross-reference ACTION_SPECS against build_available_actions()'s
    dynamic output and/or action_router.py's dispatch chain. Returns a dict
    of drift categories, each a list of action-type strings — empty lists
    mean no drift found. Callers (e.g. GET /debug/architecture) pass in
    whatever they have; either argument can be omitted.
    """
    drift = {
        "offered_but_unregistered": [],
        "dispatched_but_unregistered": [],
    }
    if available_action_types is not None:
        drift["offered_but_unregistered"] = sorted(
            set(available_action_types) - set(ACTION_SPECS)
        )
    if router_dispatched_types is not None:
        drift["dispatched_but_unregistered"] = sorted(
            set(router_dispatched_types) - set(ACTION_SPECS)
        )
    return drift
