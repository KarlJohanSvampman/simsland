"""
systems/screen_activity.py -- what someone is doing on their phone or computer (the user, 2026-11-27: "when they use
computer or phone I want to know what they are doing on it").

After a phone / computer action is carried out (brain/agent_loop.py, right after route_action), c["screen"] says what
it is, in words, from the action itself and whatever the activity found:

    c["screen"] = {"device": "phone" | "computer", "app": "Messages", "what": 'texting Rebecca: "Running late"',
                   "activity": <activity type>, "since_tick": tick, "in_their_words": <their narration>}

and c["screen_log"] keeps the last SCREEN_LOG_KEPT. The inspector shows it while that activity is going on
(frontend/src/main.js); the last few are listed under it.

Each log entry also keeps what came of it (the user, 2026-11-28: "a log of activities on phone or computer, each should
be openable to show details like results, what was found, what was learned, applied for something or just browsing
job market or e-shops"): entry["results"] = {"summary", "items": [...], "learned", "outcome", ...} read off the activity
right after the action (results()), "id", "action", "with", and "ended_tick" once that activity finishes
(on_activity_finished).
"""

SCREEN_LOG_KEPT = 30

# action type -> (device, app)
CONTINUE_WITHIN_S = 1800         # back at the same thing (nothing else on screen between): one session in the log

APPS = {
    "call": ("phone", "Phone"), "phone_call": ("phone", "Phone"), "phone_answer": ("phone", "Phone"),
    "text": ("phone", "Messages"), "phone_send_text": ("phone", "Messages"), "phone_read_text": ("phone", "Messages"),
    "phone_check": ("phone", "Home screen"), "browse_news": ("phone", "News"),
    "set_phone_alarm_clock": ("phone", "Clock"), "contact_business": ("phone", "Phone"),
    "book_appointment": ("phone", "Bookings"), "order_taxi_by_phone_call": ("phone", "Phone"),
    "order_taxi_by_phone_app": ("phone", "Taxi app"), "post_social_media": ("phone", "Social media"),
    "like_social_post": ("phone", "Social media"), "unlike_social_post": ("phone", "Social media"),
    "comment_on_social_post": ("phone", "Social media"), "check_device": ("phone", "Someone else's phone"),
    "computer_social_media": ("computer", "Facetube"), "computer_videos": ("computer", "ClipTube"),
    "computer_game": ("computer", "Games"), "computer_wiki_research": ("computer", "Encyclopedia"),
    "computer_news": ("computer", "News"), "computer_window_shopping": ("computer", "Online shop"),
    "computer_dating": ("computer", "Dating site"), "computer_job_search": ("computer", "Job site"),
    "computer_apply_for_job": ("computer", "Job site"), "write_refine_resume": ("computer", "Word processor"),
    "computer_send_email": ("computer", "Email"), "computer_respond_email": ("computer", "Email"),
    "computer_check_email": ("computer", "Email"), "browse_second_hand_marketplace": ("computer", "Marketplace"),
    "sell_prop_item_second_hand": ("computer", "Marketplace"), "buy_prop_item_second_hand": ("computer", "Marketplace"),
    "estimate_avg_sell_value": ("computer", "Marketplace"), "browse_darknet_market": ("computer", "Darknet market"),
    "order_darknet_listing": ("computer", "Darknet market"), "computer_list_stocks": ("computer", "Stocks"),
    "computer_buy_stock": ("computer", "Stocks"), "computer_sell_stock": ("computer", "Stocks"),
    "computer_check_stock_value": ("computer", "Stocks"), "computer_order_item": ("computer", "Online shop"),
    "computer_order_service": ("computer", "Services"), "check_computer_history": ("computer", "Browser history"),
    "write_diary": ("computer", "Diary"), "file_taxes": ("computer", "Tax return"),
    "computer_browse_web": ("computer", "Web browser"), "computer_search_web": ("computer", "Search"),
    "computer_download_media": ("computer", "Downloads"), "computer_ai_generation": ("computer", "AI generator"),
    "computer_stream": ("computer", "ClipTube"), "computer_debate": ("computer", "XTwat"),
}


# Activities that are on a device but started without one of the actions above (picked by the AI as an activity, or
# started by a routine): logged when they start (the user, 2026-12-10: "a kid uses the computer for journal, but it's
# never logged"). Desk activities count only when done at a computer.
ACTIVITY_APPS = {
    "doomscroll": ("phone", "Social media"), "browse_phone": ("phone", "Home screen"),
    "pay_bills": ("computer", "Online bank"), "apply_job": ("computer", "Job site"),
    "look_for_job": ("computer", "Job site"), "work_from_home": ("computer", "Work"),
    "text_person": ("phone", "Messages"), "texting": ("phone", "Messages"),
    "call_person": ("phone", "Phone"), "invite_over": ("phone", "Messages"),
    "play_computer_game": ("computer", "Games"), "watch_online_videos": ("computer", "ClipTube"),
}
AT_A_COMPUTER = {"journal": "Diary", "write": "Word processor", "study": "Encyclopedia", "do_homework": "Homework"}
ACTIVITY_WHAT = {"journal": "writing in their journal", "write": "writing", "study": "studying",
                 "do_homework": "doing homework", "doomscroll": "scrolling social media", "browse_phone": "looking at their phone",
                 "pay_bills": "paying bills", "apply_job": "applying for a job", "look_for_job": "looking at job ads",
                 "work_from_home": "working from home", "play_computer_game": "playing a computer game",
                 "watch_online_videos": "watching videos on ClipTube"}


def on_activity_started(data, world):
    """A device activity that didn't come through after_route(): on the log too."""
    data = data or {}
    t = data.get("activity_type")
    c = (world.get("characters") or {}).get(data.get("character_id"))
    if not c or not t or t in APPS:
        return None
    if t in ACTIVITY_APPS:
        device, app = ACTIVITY_APPS[t]
    elif t in AT_A_COMPUTER:
        try:
            from systems.traces import _computer_near
            if not _computer_near(c, world, data.get("target_id")):
                return None
        except Exception:                                 # noqa: BLE001
            return None
        device, app = "computer", AT_A_COMPUTER[t]
    else:
        return None
    tick = world.get("tick", 0)
    what = ACTIVITY_WHAT.get(t) or t.replace("_", " ")
    act = c.get("activity") or {}
    reason = str(act.get("reason") or "").strip()
    entry = {"device": device, "app": app, "what": what, "activity": t, "since_tick": tick}
    if reason:
        entry["in_their_words"] = reason[:160]
    c["screen"] = entry
    log = c.setdefault("screen_log", [])
    prev = log[-1] if log else None
    if prev and prev.get("activity") == t and prev.get("source") == "started" \
            and tick - int(prev.get("ended_tick") or tick) <= CONTINUE_WITHIN_S:
        # straight back to the same thing (idle time is handed out 10 minutes at a time): one session, not a new line
        prev.pop("ended_tick", None)
        prev["resumed"] = int(prev.get("resumed") or 0) + 1
        return prev
    rec = dict(entry, id=f"scr{tick}_{len(log)}", action=t, source="started")
    log.append(rec)
    del log[:-SCREEN_LOG_KEPT]
    return rec


def _who(world, action):
    chars = world.get("characters") or {}
    t = action.get("target_id") or action.get("target")
    if isinstance(t, str) and t in chars:
        return (chars[t].get("name") or t).split(" ")[0]
    return action.get("target_description") or (t if isinstance(t, str) and not t.startswith("char_") else None)


def _q(text, n=90):
    t = str(text or "").strip().replace("\n", " ")
    return f'"{t[:n]}{"…" if len(t) > n else ""}"' if t else ""


def _first_title(items, *keys):
    for it in items or []:
        if isinstance(it, str):
            return it
        if isinstance(it, dict):
            for k in keys:
                if it.get(k):
                    return str(it[k])
    return None


def _hobby(c):
    h = (c.get("hobbies") or [None])[0]
    return h.replace("_", " ") if h else None


def describe(c, world, action):
    """What they're doing on the device, in words."""
    t = action.get("type")
    act = c.get("activity") or {}
    if (act.get("screen_results") or {}).get("what"):
        return act["screen_results"]["what"]              # systems/computer_activities.py
    who = _who(world, action)
    msg = action.get("message") or action.get("body") or action.get("detail")
    if t in ("phone_send_text", "text"):
        return f"texting {who or 'someone'}" + (f": {_q(msg)}" if msg else "")
    if t in ("phone_call", "call", "contact_business", "order_taxi_by_phone_call"):
        return f"on a call with {who or 'someone'}" + (" (ordering a taxi)" if "taxi" in t else "")
    if t == "phone_answer":
        return f"answering a call{(' from ' + who) if who else ''}"
    if t == "phone_read_text":
        return f"reading messages{(' from ' + who) if who else ''}"
    if t == "phone_check":
        return "checking their phone"
    if t in ("browse_news", "computer_news"):
        h = _first_title(act.get("headlines"), "title", "headline")
        return "reading the news" + (f": {_q(h, 80)}" if h else "")
    if t == "computer_wiki_research":
        kw = act.get("research_keyword") or action.get("keyword")
        return f"looking up {kw}" if kw else "reading up on something"
    if t in ("post_social_media",):
        return "posting" + (f": {_q(action.get('content') or msg)}" if (action.get("content") or msg) else "")
    if t in ("like_social_post", "unlike_social_post", "comment_on_social_post"):
        verb = {"like_social_post": "liking", "unlike_social_post": "unliking", "comment_on_social_post": "commenting on"}[t]
        return f"{verb} {who + chr(39) + 's' if who else 'a'} post" + (f": {_q(msg)}" if t == "comment_on_social_post" and msg else "")
    if t == "computer_social_media":
        return "scrolling social media" + (f" -- {who}'s page" if who else "")
    if t == "computer_videos":
        topic = action.get("detail") or action.get("target_description") or _hobby(c)
        return f"watching videos{(' about ' + topic) if topic else ''}"
    if t == "computer_game":
        g = action.get("detail") or action.get("target_description")
        return f"playing {g}" if g else "playing a game"
    if t == "computer_window_shopping":
        what = action.get("detail") or action.get("target_description")
        return f"browsing an online shop{(' for ' + what) if what else ''}"
    if t == "computer_dating":
        return "on a dating site"
    if t == "computer_job_search":
        first = _first_title(act.get("job_listings"), "title", "job_title")
        n = len(act.get("job_listings") or [])
        return f"looking at job ads{(' -- ' + str(n) + ' found, e.g. ' + first) if first else ''}"
    if t == "computer_apply_for_job":
        return f"applying for {action.get('detail') or action.get('target_description') or 'a job'}"
    if t == "write_refine_resume":
        return "working on their CV"
    if t in ("computer_send_email", "computer_respond_email"):
        subj = action.get("subject")
        return f"writing an email to {who or 'someone'}" + (f" -- {_q(subj, 60)}" if subj else (f": {_q(msg)}" if msg else ""))
    if t == "computer_check_email":
        n = act.get("unread_email_count")
        return f"checking email{(' (' + str(n) + ' unread)') if n is not None else ''}"
    if t in ("computer_buy_stock", "computer_sell_stock", "computer_check_stock_value", "computer_list_stocks"):
        sp = act.get("stock_price") or {}
        tick = sp.get("ticker") or action.get("ticker") or action.get("detail")
        verb = {"computer_buy_stock": "buying", "computer_sell_stock": "selling",
                "computer_check_stock_value": "checking", "computer_list_stocks": "browsing"}[t]
        return f"{verb} stocks{(' -- ' + str(tick)) if tick else ''}" + (f" at {sp['price']}" if sp.get("price") else "")
    if t in ("computer_order_item", "computer_order_service"):
        what = action.get("detail") or action.get("target_description") or (act.get("order_result") or {}).get("template_id")
        return f"ordering {str(what).replace('_', ' ') if what else 'something'} online"
    if t in ("browse_second_hand_marketplace", "browse_darknet_market"):
        first = _first_title(act.get("marketplace_listings") or act.get("darknet_listings"), "title", "name")
        place = "the darknet market" if "darknet" in t else "second-hand listings"
        return f"browsing {place}" + (f" -- e.g. {first}" if first else "")
    if t in ("sell_prop_item_second_hand", "buy_prop_item_second_hand", "order_darknet_listing"):
        return f"{'selling' if 'sell' in t else 'buying'} {action.get('detail') or action.get('target_description') or 'something'}"
    if t == "estimate_avg_sell_value":
        return "checking what something would sell for"
    if t == "check_device":
        return f"going through {who + chr(39) + 's' if who else 'someone else' + chr(39) + 's'} phone"
    if t == "check_computer_history":
        return "looking through the browser history"
    if t == "write_diary":
        return "writing in their diary"
    if t == "set_phone_alarm_clock":
        return f"setting an alarm{(' for ' + str(action.get('detail'))) if action.get('detail') else ''}"
    if t == "book_appointment":
        return f"booking {action.get('detail') or action.get('target_description') or 'an appointment'}"
    if t == "order_taxi_by_phone_app":
        return "ordering a taxi in the app"
    return APPS.get(t, ("", t.replace("_", " ")))[1]


def after_route(c, world, action):
    """Called once a phone / computer action has been carried out."""
    t = (action or {}).get("type")
    if t not in APPS:
        return None
    device, app = APPS[t]
    if (c.get("activity") or {}).get("then_action"):
        return None                                       # still walking to the computer: logged once they sit down
    app = ((c.get("activity") or {}).get("screen_results") or {}).get("platform") or app
    if device == "computer" and (c.get("activity") or {}).get("device") == "phone":
        device = "phone"                                  # the same apps on a phone
    entry = {"device": device, "app": app, "what": describe(c, world, action), "activity": (c.get("activity") or {}).get("type") or t,
             "since_tick": world.get("tick", 0)}
    reason = str(action.get("reason") or "").strip()
    if reason:
        entry["in_their_words"] = reason[:160]
    c["screen"] = entry
    if t in ("phone_check", "phone_read_text", "computer_check_email", "phone_answer"):
        try:                                              # looked at the phone: what was waiting on it is seen
            from systems.talk_scripts import seen_on_phone
            seen_on_phone(world, c, email="email" in t)
        except Exception:                                 # noqa: BLE001
            pass
    log = c.setdefault("screen_log", [])
    if log and log[-1].get("source") == "started" and log[-1].get("since_tick") == world.get("tick", 0):
        log.pop()                                         # the same thing, just logged as it started: this says more
    rec = {k: entry[k] for k in ("device", "app", "what", "since_tick")}
    rec.update(id=f"scr{world.get('tick', 0)}_{len(log)}", action=t, activity=entry["activity"])
    who = action.get("target_id") or action.get("target")
    if isinstance(who, str) and who in (world.get("characters") or {}):
        rec["with"] = who
    if entry.get("in_their_words"):
        rec["in_their_words"] = entry["in_their_words"]
    try:
        res = results(c, world, action)
        if res:
            rec["results"] = res
    except Exception as exc:                              # noqa: BLE001
        print(f"[screen_activity] results: {exc!r}")
    log.append(rec)
    del log[:-SCREEN_LOG_KEPT]
    return entry


def _money(v):
    try:
        return f"${float(v):,.2f}"
    except (TypeError, ValueError):
        return None


def results(c, world, action):
    """What came of it, from the activity the action just started (and what it changed): {"summary", "items",
    "learned", "outcome", ...} -- or None when there's nothing to show beyond what they did."""
    t = action.get("type")
    act = c.get("activity") or {}
    out = {}
    if act.get("screen_results"):
        res = act["screen_results"]
        return {k: v for k, v in res.items() if k in ("summary", "items", "outcome", "learned", "category", "platform")}
    if t == "computer_job_search":
        jobs = act.get("job_listings") or []
        out["summary"] = f"{len(jobs)} job ads"
        out["items"] = [" -- ".join(x for x in (
            j.get("title"), str(j.get("company_id") or "").replace("_", " ") or None,
            (_money(j.get("hourly_wage")) + "/h") if _money(j.get("hourly_wage")) else None,
            j.get("work_mode"), (f"needs {j['degree_required']}" if j.get("degree_required") not in (None, "", "none") else None))
            if x) for j in jobs[:10] if isinstance(j, dict)]
    elif t == "computer_apply_for_job":
        jid = action.get("job_id") or action.get("target")
        job = next((j for j in world.get("job_listings") or [] if j.get("id") == jid), None)
        if job:
            out["applied_for"] = f"{job.get('title')} at {str(job.get('company_id') or '').replace('_', ' ')}"
        app = c.get("job_application") or {}
        if app.get("job_id") == jid:
            out["outcome"] = "invited to the next stage: " + str((app.get("stages") or ["interview"])[0]).replace("_", " ")
        elif jid:
            mem = next((m.get("text") for m in reversed(c.get("memories") or []) if "Applied for" in str(m.get("text"))), None)
            out["outcome"] = mem or "not taken further"
    elif t == "computer_wiki_research":
        out["looked_up"] = act.get("research_keyword") or action.get("keyword")
        if act.get("research_result"):
            out["learned"] = act["research_result"]
        else:
            k = next((k for k in reversed(c.get("knowledge") or []) if k.get("topic") == out.get("looked_up")), None)
            if k:
                out["learned"] = str(k.get("summary") or "")[:300]
    elif t in ("computer_news", "browse_news"):
        if act.get("headlines"):
            out["items"] = list(act["headlines"])[:8]
            out["summary"] = f"{len(out['items'])} headlines"
    elif t in ("browse_second_hand_marketplace", "browse_darknet_market"):
        ls = act.get("marketplace_listings") or act.get("darknet_listings") or []
        out["summary"] = f"{len(ls)} listings"
        out["items"] = [" -- ".join(x for x in (l.get("title") or l.get("name") or l.get("template_id"),
                                               _money(l.get("asking_price") or l.get("price"))) if x)
                        for l in ls[:10] if isinstance(l, dict)]
    elif t in ("computer_order_item", "computer_order_service", "buy_prop_item_second_hand", "order_darknet_listing"):
        r = act.get("order_result") or act.get("purchase") or {}
        what = action.get("detail") or action.get("target_description") or r.get("template_id") or action.get("target")
        out["bought"] = str(what).replace("_", " ") if what else None
        if isinstance(r, dict) and r:
            out["outcome"] = ("ordered" + (f" -- {_money(r.get('price') or r.get('cost'))}" if _money(r.get('price') or r.get('cost')) else "")
                              + (f", arriving {r['eta']}" if r.get("eta") else "")) if r.get("success", True) else f"failed: {r.get('error')}"
    elif t == "sell_prop_item_second_hand":
        l = act.get("listing") or {}
        if l:
            out["listed"] = f"{l.get('title') or l.get('template_id')} for {_money(l.get('asking_price')) or '?'}"
    elif t in ("computer_buy_stock", "computer_sell_stock", "computer_check_stock_value", "computer_list_stocks"):
        sp = act.get("stock_price") or {}
        if sp:
            out["outcome"] = f"{sp.get('ticker')} at {_money(sp.get('price'))}"
        if act.get("stock_list"):
            out["items"] = [f"{s.get('ticker')}: {_money(s.get('price'))}" for s in act["stock_list"][:10] if isinstance(s, dict)]
    elif t in ("computer_check_email",):
        threads = act.get("email_threads") or []
        out["summary"] = f"{len(threads)} email threads, {act.get('unread_email_count') or 0} waiting for an answer"
        out["items"] = [f"{t2.get('with_name') or t2.get('with') or ''}: {t2.get('topic') or ''}" for t2 in threads[:8]]
    elif t in ("computer_send_email", "computer_respond_email"):
        out["sent"] = {"to": action.get("to") or action.get("target"), "subject": action.get("subject"),
                       "body": str(action.get("body") or action.get("message") or "")[:400]}
    elif t in ("phone_send_text", "text"):
        out["sent"] = {"to": action.get("target_id") or action.get("target"), "body": str(action.get("message") or "")[:400]}
    elif t == "phone_check":
        r = act.get("phone_check_result") or {}
        if r:
            out["outcome"] = f"{r.get('missed_calls', 0)} missed calls, {r.get('unread_messages', 0)} unread messages"
    elif t in ("post_social_media", "comment_on_social_post"):
        out["posted"] = str(action.get("content") or action.get("text") or action.get("message") or "")[:300]
    elif t == "computer_window_shopping":
        what = action.get("detail") or action.get("target_description")
        out["outcome"] = f"just browsing{(' for ' + str(what)) if what else ''} -- nothing bought"
    elif t == "write_refine_resume":
        out["outcome"] = f"CV quality now {round(float(c.get('resume_quality') or 0) * 100)}%"
    if act.get("research_result") and "learned" not in out:
        out["learned"] = act["research_result"]
    out = {k: v for k, v in out.items() if v not in (None, "", [], {})}
    return out or None


def on_activity_finished(data, world):
    """The phone / computer activity is over: when, on its log entry."""
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    if not c or not c.get("screen_log"):
        return
    last = c["screen_log"][-1]
    if last.get("activity") == data.get("activity_type") and not last.get("ended_tick"):
        last["ended_tick"] = world.get("tick", 0)


from core.event_bus import subscribe as _subscribe       # noqa: E402
_subscribe("activity_finished", on_activity_finished)
_subscribe("activity_started", on_activity_started)


def current(c):
    """What's on their screen right now, or None (the activity has moved on)."""
    s = c.get("screen")
    act = (c.get("activity") or {}).get("type")
    if s and act and act == s.get("activity"):
        return s
    return None
