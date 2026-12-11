"""systems/romances.py: the record kept in step with the labels, the story, occasions and the fulfilment score,
affairs as their own records with who knows, the actions, prompt lines."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.romances as R                                # noqa: E402

FAILED = []


def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        FAILED.append(name)


def char(cid, name, age, hh):
    return {"id": cid, "name": name, "age": age, "household_id": hh, "building_id": hh, "relationships": {},
            "active_intentions": [], "cognition": {}, "traits": [], "conversation_log": []}


def label(a, b, *ls):
    for x, y in ((a, b), (b, a)):
        rel = x["relationships"].setdefault(y["id"], {})
        rel.setdefault("labels", []).extend(l for l in ls if l not in rel.get("labels", []))


w = {"tick": 10 * 86400, "calendar": {"year": 2026, "month": 12, "day": 11, "hour": 20, "minute": 0},
     "characters": {}, "households": {}}
pat = char("pat", "Patrick Moore", 29, "h1")
mar = char("mar", "Margaret Moore", 28, "h1")
dan = char("dan", "Daniel Martinez", 40, "h2")
kid = char("kid", "Lily Moore", 0.2, "h1")
kid["parent_ids"] = ["pat", "mar"]
for c in (pat, mar, dan, kid):
    w["characters"][c["id"]] = c
R._ask_backstory = lambda world, r: R._plain_backstory(world, r)

# married couple from the start
label(pat, mar, "spouse")
R.sync(w)
r = R.find(w, "pat", "mar")
check("a married couple gets a record at stage married", r and r["stage"] == "married")
check("... with both partners linked", r["id"] in pat["romance_ids"] and r["id"] in mar["romance_ids"])
R.sweep(w)
check("... a backstory (plain when the model isn't there)", any(s["kind"] == "before_sim" for s in r["story"]))
check("... moved in, and their baby is theirs", any(s["kind"] == "moved_in" for s in r["story"]) and "kid" in r["children"])

# sex: an occasion, satisfaction, fulfilment
sess = {"participants": ["pat", "mar"], "initiator": "pat", "started_tick": w["tick"] - 20 * 60, "round": 1,
        "foreplay_quality": 0.8, "orgasm": {"pat": 100, "mar": 60}, "acts_performed_on": {"pat": [], "mar": []},
        "climaxed": {"pat": True}}
pat["libido_state"] = {"tension": 0.9, "unmet_days": 3}
mar["libido_state"] = {"tension": 0.1}
occ = R.record_occasion(w, sess)
check("an occasion is recorded", occ and r["occasions"][-1] is occ and occ["minutes"] == 20)
check("each has their own reason", occ["reasons"]["pat"] in R.REASONS and occ["reasons"]["mar"] in ("to_please", "duty"))
check("pleasing the other succeeds when they're pleased",
      occ["reasons"]["mar"] != "to_please" or occ["satisfaction"]["mar"] == occ["satisfaction"]["pat"])
check("fulfilment score computed for both", all(0 <= r["sides"][x]["fulfilment"] <= 10 for x in ("pat", "mar"))
      and r["sides"]["pat"]["fulfilment_parts"])
R.note_refusal(w, pat, mar)
check("a refusal is counted", r.get("refusals"))

# an affair: its own record, cheating on the marriage, secret
label(pat, dan, "affair")
R.sync(w)
a = R.find(w, "pat", "dan")
check("an affair is a romance of its own, secret", a and a["secret"] and r["id"] in a["cheats_on"])
check("... the secret on Patrick's side of the marriage", any(s["with"] == "dan" and s["partner_knows"] == "no"
                                                             for s in r["sides"]["pat"]["secrets"]))
lines = " ".join(R.prompt_lines(pat, w))
check("Patrick's prompt: his secret", "Your secret" in lines and "Daniel" in lines)
check("Margaret's prompt doesn't show it", "Daniel" not in " ".join(R.prompt_lines(mar, w)))
check("confess offered to the cheater", "confess_affair" in R.offered_actions(pat, w))
trust_before = r["sides"]["mar"]["contentment"]["trust"]
R.route(pat, w, {"type": "confess_affair", "target_id": "mar", "about": "I've been seeing Daniel"})
check("confessing: she knows, trust drops, an issue, a milestone",
      r["sides"]["pat"]["secrets"][0]["partner_knows"] == "told" and r["sides"]["mar"]["contentment"]["trust"] < trust_before
      and r["issues"] and any(s["kind"] == "affair_found" for s in r["story"]))

# dating -> proposal -> engaged (a wedding project)
sam = char("sam", "Sam Lee", 30, "h3")
jo = char("jo", "Jo Park", 31, "h4")
w["characters"].update(sam=sam, jo=jo)
import systems.projects as P                               # noqa: E402
P._submit = lambda *a, **k: None
R.route(sam, w, {"type": "ask_out", "target_id": "jo", "about": "dinner at the Italian place"})
s = R.find(w, "sam", "jo")
check("asking out: an exploratory record and a question for Jo", s and s["stage"] == "exploratory" and s.get("pending")
      and "answer_romance" in R.offered_actions(jo, w))
R.route(jo, w, {"type": "answer_romance", "about": "yes, I'd love to"})
check("yes -> dating, a first date in the story", s["stage"] == "dating" and any(x["kind"] == "first_date" for x in s["story"]))
R.route(sam, w, {"type": "define_relationship", "target_id": "jo", "about": "let's be exclusive"})
R.route(jo, w, {"type": "answer_romance", "about": "yes"})
check("agreeing to be exclusive -> committed", s["stage"] == "committed" and s["arrangement"] == "exclusive")
R.route(sam, w, {"type": "propose_marriage", "target_id": "jo"})
R.route(jo, w, {"type": "answer_romance", "about": "yes!"})
check("a yes to a proposal -> engaged, and a wedding project", s["stage"] == "engaged"
      and any(p["title"] == "Our wedding" for p in P.all_projects(w).values()))

# breakup via labels, then back together
label(sam, jo, "ex")
for x, y in ((sam, jo), (jo, sam)):
    x["relationships"][y["id"]]["labels"] = ["ex"]
R.sync(w)
check("exes: the record stays, stage ended", s["stage"] == "ended" and s["id"] in R.all_romances(w))
R.route(sam, w, {"type": "get_back_together", "target_id": "jo", "about": "I miss you"})
R.route(jo, w, {"type": "answer_romance", "about": "yes"})
check("back together on the same record", s["stage"] == "dating" and any(x["kind"] == "back_together" for x in s["story"]))

# a big fight between partners
R.on_conflict_escalated({"stage": "hostile_confrontation", "parties": ["pat", "mar"]}, w)
check("a big fight is a milestone and hurts communication", any(x["kind"] == "big_fight" for x in r["story"])
      and r["sides"]["pat"]["contentment"]["communication"] < 6)

# death -> widowed
pat["alive"] = False
R.sync(w)
check("a partner dies -> widowed", r["stage"] == "widowed")

# a touch between adults starts an exploratory record; not for minors
teen = char("teen", "Teen", 16, "h5")
w["characters"]["teen"] = teen
R.on_touch(w, teen, dan, "kiss_peck")
check("no romance records for minors", R.find(w, "teen", "dan") is None)
R.on_touch(w, jo, dan, "kiss_peck")
check("a kiss between adults: exploratory, a first kiss", (R.find(w, "jo", "dan") or {}).get("stage") == "exploratory"
      and any(x["kind"] == "first_kiss" for x in R.find(w, "jo", "dan")["story"]))

print("ALL PASSED" if not FAILED else f"FAILED: {len(FAILED)}")

# family never gets a romance record
w2 = {"tick": 1, "characters": {}}
mum = char("mum", "Mum", 50, "h9")
son = char("son", "Son", 22, "h9")
son["parent_ids"] = ["mum"]
w2["characters"].update(mum=mum, son=son)
mum["relationships"]["son"] = {"labels": ["child"], "intimacy_stage": 2}
son["relationships"]["mum"] = {"labels": ["parent"], "intimacy_stage": 2}
R.sync(w2)
R.on_touch(w2, mum, son, "cuddle")
check("family: no romance from hugs and cuddles", not R.all_romances(w2))
print("ALL PASSED" if not FAILED else f"FAILED: {len(FAILED)}")
