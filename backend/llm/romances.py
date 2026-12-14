"""
llm/romances.py -- the model calls behind systems/romances.py. Pure: plain data in, cleaned data out (None when the
model couldn't answer), so each runs on a systems/bg_llm worker.

  backstory(req)  how a couple who start the sim together got there: when and where they met, their first date,
                  moving in, the engagement and wedding -- as dated milestones before the sim began.
"""

import json
import re

from llm.llm_client import call_llm_safe
from llm.llm_gate import run_llm_call, PRIORITY_BACKGROUND

KINDS = ("first_met", "first_date", "first_kiss", "together", "moved_in", "engaged", "married")


async def _backstory(req):
    a, b = req["a"], req["b"]
    kids = ", ".join(f"{n} ({age})" for n, age in req.get("children") or []) or "none"
    prompt = f"""{a['name']} ({a['age']}{', ' + a['job'] if a.get('job') else ''}) and {b['name']} ({b['age']}{', ' + b['job'] if b.get('job') else ''}) are a couple ({req['stage']}). Children: {kids}. Today is {req.get('today')}.

Write how they got here, briefly and plausibly for their ages and children (they met before the oldest child was born).
STRICT JSON:
{{"summary": <two or three sentences: how they met and got together>,
  "milestones": [<in order; only those that fit: {{"kind": <one of {', '.join(KINDS)}>, "when": <YYYY-MM or YYYY>, "text": <one short sentence>}}>]}}"""
    messages = [{"role": "system", "content": "You write short, believable life histories for characters in a life "
                                              "simulation. Return STRICT JSON only."},
                {"role": "user", "content": prompt}]
    res = await call_llm_safe(messages, session={"history": []}, char_id=None, max_tokens=500)
    if isinstance(res, dict) and res.get("error"):
        return None
    text = res.get("text", "") if isinstance(res, dict) else res
    if not isinstance(text, str) or "{" not in text:
        return None
    try:
        d = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except Exception:                                     # noqa: BLE001
        return None
    ms = []
    for m in d.get("milestones") or []:
        if not isinstance(m, dict) or m.get("kind") not in KINDS or not str(m.get("text") or "").strip():
            continue
        when = str(m.get("when") or "").strip()
        ms.append({"kind": m["kind"], "when": when if re.fullmatch(r"\d{4}(-\d{2})?", when) else None,
                   "text": str(m["text"]).strip()[:200]})
    summary = str(d.get("summary") or "").strip()[:400]
    if not summary and not ms:
        return None
    return {"summary": summary, "milestones": ms[:7]}


def backstory(req):
    r = run_llm_call(_backstory(req), priority=PRIORITY_BACKGROUND)
    return r if isinstance(r, dict) else None


# ── the weekly review: one partner, in private ──────────────────────────────────────────────────────────────────────

ASPECTS = ("affection", "sex", "trust", "communication", "fairness", "fun", "commitment", "future")


async def _review(req):
    cs = req.get("contentment") or {}
    prompt = f"""{req['name']} ({req['age']}; {', '.join(req.get('traits') or []) or 'no notable traits'}) thinks back, in private, over the last week with {req['partner']} ({req['stage']}{', ' + req['arrangement'] if req.get('arrangement') not in (None, 'undefined') else ''}).

Their story: {' | '.join(req.get('story') or []) or '(nothing recorded)'}
This week: {' | '.join(req.get('week') or []) or 'nothing much happened between them'}
Sex: {req.get('sex')} How fulfilled they've felt as a lover: {req.get('fulfilment')}/10 ({json.dumps(req.get('fulfilment_parts') or {})}).
How they've rated things so far (0-10): {json.dumps({k: round(v, 1) for k, v in cs.items()})}
Open issues: {'; '.join(req.get('issues') or []) or 'none'}
{('Their own secret: ' + '; '.join(req['secrets'])) if req.get('secrets') else ''}
{('They have been jealous of: ' + ', '.join(req['jealous_of'])) if req.get('jealous_of') else ''}
{('Their partner asked them: ' + ' / '.join(req['asked_by_partner'])) if req.get('asked_by_partner') else ''}

As {req['name']}, honestly and in character. STRICT JSON:
{{"ratings": {{<each of {', '.join(ASPECTS)}>: [<0-10>, <why, a few words>]}},
  "rating_of_them": {{"attraction": <0-10>, "treats_me": <0-10>, "reliable": <0-10>}},
  "feeling": <one sentence, how they feel about the relationship this week>,
  "raise": [<things they want to bring up with {req['partner']}, 0-3 short lines>],
  "keep_quiet": [<things they'd rather not say, 0-2 short lines>],
  "question": <one thing they want {req['partner']} to answer, or null>,
  "willing": <true if they're up for an honest talk this week>}}"""
    messages = [{"role": "system", "content": "You voice a character in a life simulation reflecting privately on "
                                              "their relationship. Honest, specific, in character; no explicit detail. "
                                              "Return STRICT JSON only."},
                {"role": "user", "content": prompt}]
    res = await call_llm_safe(messages, session={"history": []}, char_id=None, max_tokens=700)
    if isinstance(res, dict) and res.get("error"):
        return None
    text = res.get("text", "") if isinstance(res, dict) else res
    if not isinstance(text, str) or "{" not in text:
        return None
    try:
        d = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except Exception:                                     # noqa: BLE001
        return None
    ratings = {}
    for a, v in (d.get("ratings") or {}).items() if isinstance(d.get("ratings"), dict) else []:
        if a not in ASPECTS:
            continue
        try:
            score, why = (v[0], v[1] if len(v) > 1 else "") if isinstance(v, list) else (v, "")
            ratings[a] = [max(0.0, min(10.0, float(score))), str(why)[:80]]
        except (TypeError, ValueError):
            continue
    rot = {}
    for k in ("attraction", "treats_me", "reliable"):
        try:
            rot[k] = max(0.0, min(10.0, float((d.get("rating_of_them") or {}).get(k))))
        except (TypeError, ValueError):
            pass
    lines = lambda v, n: [str(x).strip()[:120] for x in (v or []) if str(x).strip()][:n]
    q = d.get("question")
    return {"ratings": ratings, "rating_of_them": rot, "feeling": str(d.get("feeling") or "").strip()[:200] or None,
            "raise": lines(d.get("raise"), 3), "keep_quiet": lines(d.get("keep_quiet"), 2),
            "question": str(q).strip()[:160] if q and str(q).strip().lower() not in ("null", "none") else None,
            "willing": bool(d.get("willing"))}


def review(req):
    r = run_llm_call(_review(req), priority=PRIORITY_BACKGROUND)
    return r if isinstance(r, dict) else None


# ── an encounter: the whole time, written once ──────────────────────────────────────────────────────────────────────

async def _encounter(req):
    a, b = req["a"], req["b"]
    def who(p):
        prefs = p.get("prefs") or {}
        return (f"{p['name']} ({p['age']}, {p.get('sex') or '?'}; {', '.join(p.get('traits') or []) or 'no notable traits'}; "
                f"likes: {', '.join(prefs.get('likes') or []) or 'nothing in particular'}; "
                f"won't: {', '.join(prefs.get('hard_nos') or []) or 'nothing listed'}; "
                f"why now: {req['reasons'].get(p['id'], 'release').replace('_', ' ')})")
    prompt = f"""Two adults in a life simulation are about to have sex ({req.get('stage') or 'no relationship stage'}): {req['initiator']} started it.
- {who(a)}
- {who(b)}
Where: {req['place']}. Pace they're heading for: {req['pace']}. Protection: {req['protection']}.
Their story: {' | '.join(req.get('story') or []) or '(nothing recorded)'}
How kinky each can enjoy it, on a 0-5 scale (below the first number they can't really get into it; above the second
they're uncomfortable): {', '.join(f"{p['name']} {kr[0]:g}-{kr[1]:g}" for p in (a, b) for kr in [(req.get('kink_range') or {}).get(p['id'], [0, 2])])}.
Helpers they've agreed on together: {', '.join((req.get('agreed') or {}).get('helpers') or []) or 'none yet'}. Could be at hand: {', '.join(req.get('helpers_at_hand') or []) or 'nothing'}.
Using a helper they haven't agreed on is pushing a boundary.

Decide how it goes, true to who they are and why each is there. Someone there "to please" the other is satisfied
when the other is pleased. Write each side's account the way that person would remember it afterwards: a few
sentences about the mood, closeness, what they liked or didn't -- tasteful, NO explicit sexual detail.
STRICT JSON:
{{"minutes": <how long, 3-120>,
  "accounts": {{"{a['id']}": <{a['name']}'s account>, "{b['id']}": <{b['name']}'s account>}},
  "satisfaction": {{"{a['id']}": <0-10>, "{b['id']}": <0-10>}},
  "finished": {{"{a['id']}": <true/false>, "{b['id']}": <true/false>}},
  "kinkiness": <0-5, how kinky it actually got>,
  "helpers": [<helpers they actually used, from: toys, lingerie, roleplay, watching something>],
  "cuddle": <true/false>,
  "after": {{"{a['id']}": <what they say afterwards, a few words, or null>, "{b['id']}": <same>}}}}"""
    messages = [{"role": "system", "content": "You write tasteful, non-explicit accounts of intimate moments between "
                                              "adult characters in a life simulation. Return STRICT JSON only."},
                {"role": "user", "content": prompt}]
    res = await call_llm_safe(messages, session={"history": []}, char_id=None, max_tokens=700)
    if isinstance(res, dict) and res.get("error"):
        return None
    text = res.get("text", "") if isinstance(res, dict) else res
    if not isinstance(text, str) or "{" not in text:
        return None
    try:
        d = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except Exception:                                     # noqa: BLE001
        return None
    ids = (a["id"], b["id"])
    out = {"accounts": {}, "satisfaction": {}, "finished": {}, "after": {}, "cuddle": bool(d.get("cuddle"))}
    try:
        out["minutes"] = max(3, min(120, int(d.get("minutes"))))
    except (TypeError, ValueError):
        out["minutes"] = None
    try:
        out["kinkiness"] = max(0, min(5, int(d.get("kinkiness"))))
    except (TypeError, ValueError):
        pass
    known = ("toys", "lingerie", "roleplay", "watching something")
    out["helpers"] = [h for h in (d.get("helpers") or []) if isinstance(h, str) and h in known][:3]
    for i in ids:
        acc = str(((d.get("accounts") or {}).get(i)) or "").strip()
        if acc:
            out["accounts"][i] = acc[:500]
        try:
            out["satisfaction"][i] = max(0.0, min(10.0, float((d.get("satisfaction") or {}).get(i))))
        except (TypeError, ValueError):
            pass
        f = (d.get("finished") or {}).get(i)
        if isinstance(f, bool):
            out["finished"][i] = f
        after = (d.get("after") or {}).get(i)
        if after and str(after).strip().lower() not in ("null", "none"):
            out["after"][i] = str(after).strip()[:120]
    return out


def encounter(req):
    r = run_llm_call(_encounter(req), priority=PRIORITY_BACKGROUND)
    return r if isinstance(r, dict) else None
