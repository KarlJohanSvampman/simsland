"""Every roll of the dice left in the code, and why it is there. A new one fails here until it is written down: what a character feels or does
isn't decided by dice (docs/meters_and_states.md). Run: python -m pytest -q tests/test_dice_list.py"""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROLL = re.compile(r"\b(?:_?random|rng|rnd|r|_r|_rng)\.random\(\)|\.chance\(")

DICE = {
    "How well something succeeds": {
        "brain/agent_loop.py": 1,
        "systems/action_router.py": 1,
        "systems/contested_checks.py": 2,
        "systems/domestic_control.py": 2,
        "systems/driver_license.py": 1,
        "systems/grapple.py": 1,
        "systems/hostile_actions.py": 3,
        "systems/id_check.py": 1,
        "systems/misunderstanding.py": 2,
        "systems/police_report.py": 1,
        "systems/prop_locks.py": 1,
        "systems/spying.py": 2,
        "systems/stealth.py": 2,
        "systems/unguarded.py": 1,
        "systems/video_games.py": 3,
    },
    "Luck, accidents and illness": {
        "brain/agent_wake.py": 1,
        "systems/activities.py": 1,
        "systems/addictions.py": 1,
        "systems/baby.py": 1,
        "systems/chores.py": 1,
        "systems/contagion.py": 3,
        "systems/encounters.py": 1,
        "systems/exercise.py": 1,
        "systems/exhaustion.py": 1,
        "systems/harassment.py": 2,
        "systems/health.py": 23,
        "systems/impulse.py": 1,
        "systems/lateness.py": 1,
        "systems/nutrition.py": 1,
        "systems/pleasure.py": 1,
        "systems/pregnancy.py": 2,
        "systems/rival_cascade.py": 2,
        "systems/sports.py": 3,
        "systems/sports_leagues.py": 2,
        "systems/stis.py": 3,
        "systems/traffic.py": 1,
        "systems/weather.py": 1,
    },
    "Who somebody is when they are made": {
        "llm/mentality_compiler.py": 1,
        "systems/character_gen.py": 14,
        "systems/condoms.py": 2,
        "systems/family.py": 4,
        "systems/fandom.py": 5,
        "systems/home_stock.py": 2,
        "systems/inspiration.py": 1,
        "systems/leisure.py": 2,
        "systems/mental_health_gen.py": 2,
        "systems/relative_gen.py": 1,
        "systems/religious_repression.py": 3,
        "systems/social_projects.py": 1,
        "systems/social_script.py": 2,
        "systems/vision.py": 2,
        "systems/voice.py": 3,
        "systems/wardrobe.py": 2,
        "world/generate_world.py": 1,
    },
    "The town, the job market, the law, politics and people who aren't characters": {
        "systems/child_cognition.py": 1,
        "systems/computer_activities.py": 3,
        "systems/crime.py": 11,
        "systems/darknet.py": 3,
        "systems/detective_work.py": 4,
        "systems/diplomacy.py": 5,
        "systems/emergency.py": 2,
        "systems/evening_tasks.py": 1,
        "systems/insurance_market.py": 2,
        "systems/investigations.py": 1,
        "systems/jobs.py": 5,
        "systems/law.py": 2,
        "systems/offgrid.py": 4,
        "systems/promises.py": 2,
        "systems/scheduling.py": 1,
        "systems/talk_scripts.py": 1,
        "systems/tv_news.py": 1,
        "systems/venues.py": 3,
    },
    "Asked for by the user": {
        "systems/conviction.py": 2,
        "systems/dinner.py": 1,
        "systems/memory_consolidation.py": 1,
        "systems/memory_detail.py": 1,
        "systems/pending_choices.py": 3,
        "systems/topic_lists.py": 3,
    },
}


def test_no_new_dice():
    allowed = {p: n for group in DICE.values() for p, n in group.items()}
    paths = [p for d in ("systems", "brain", "core", "llm", "world", "cpl") for p in glob.glob(os.path.join(ROOT, d, "*.py"))]
    found = {}
    for p in paths + [os.path.join(ROOT, "sim_loop.py")]:
        with open(p, encoding="utf-8") as f:
            n = sum(1 for line in f if ROLL.search(line.split("#")[0]) and "def " not in line)
        if n:
            found[os.path.relpath(p, ROOT).replace(os.sep, "/")] = n
    new = {p: n for p, n in found.items() if n > allowed.get(p, 0)}
    assert not new, f"dice that aren't on the list (use systems/build_up.py, or write down why): {new}"
