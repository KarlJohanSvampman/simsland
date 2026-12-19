"""
The GM loop for one character (spec sections 2, 11 and 13):

  DATA TYPES -> ASYNC RESOLVER -> SUBJECTIVE FILTER + SEMANTIC COMPILER ->
  OPTION GENERATOR -> LLM -> VALIDATE -> EXECUTE -> SESSION

Each stage is a separate, replaceable object; this class only sequences them.
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..config import Settings
from ..contracts.decisions import (
    ActionRequest, ActionResult, LLMDecision, ValidatedDecision,
)
from ..contracts.situation_instance import NarrativeContext, SituationPrompt
from ..data.registry import Registry, build_default_registry
from ..data.resolver import Resolution, Resolver
from ..decisions import executor
from ..decisions.options import DecisionContext, Option, OptionGenerator
from ..situations.library import default_registry
from ..situations.registry import CompiledSituation, SituationRegistry
from ..decisions.validator import Choice, ChoiceRejected, parse_choice, parse_freeform_choice
from ..llm.client import LLMClient
from ..narrative.compiler import ConsciousnessSnapshot, compile_snapshot
from ..sessions.manager import SessionManager
from ..simulation.client import SimulationClient
from . import decisions as prompts

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 2
REPEAT_COOLDOWN_TICKS = 3600  # first try + one corrective retry


@dataclass
class Prepared:
    char_id: str
    wake_reason: Optional[str]
    profile: str
    resolution: Resolution
    snapshot: ConsciousnessSnapshot
    options: List[Option]
    messages: List[Dict[str, str]]
    tick: Optional[int] = None
    situation: Optional[CompiledSituation] = None
    # Real Spec A objects (contracts/situation_instance.py) -- the exact
    # narrative/options the LLM is about to see, given the canonical shape,
    # not a second prompt-building pass. Only populated when a real
    # situation compiled (options-only, generic-menu decisions have no
    # SituationInstance to narrate).
    situation_prompt: Optional[SituationPrompt] = None
    mode: str = "options"  # "options" | "freeform"


@dataclass
class DecisionRecord:
    char_id: str
    wake_reason: Optional[str]
    profile: str
    waves: List[List[str]]
    errors: Dict[str, str]
    options: List[Dict[str, str]]
    prompt: List[Dict[str, str]]
    situation_id: Optional[str] = None
    unresolved: List[Dict[str, str]] = field(default_factory=list)
    thought: Optional[str] = None
    speech: Optional[str] = None
    problems: List[str] = field(default_factory=list)
    replies: List[str] = field(default_factory=list)
    rejections: List[str] = field(default_factory=list)
    choice_id: Optional[str] = None
    via: Optional[str] = None            # id | index | only_option | fallback | freeform
    fallback: bool = False
    executed: bool = False
    action: Optional[Dict[str, Any]] = None
    simsland_response: Optional[Dict[str, Any]] = None
    elapsed_ms: int = 0
    finished_at: float = field(default_factory=time.time)
    mode: str = "options"  # options | freeform
    freeform_probability: float = 0.0
    # Real Spec A objects (contracts/decisions.py) for the same decision --
    # LLMDecision/ValidatedDecision wrap the already-validated Choice
    # (simsland_mw/decisions/validator.py already enforces every runtime
    # invariant the spec asks for; these are the canonical shape that
    # validated Choice is carried in, not a second validation pass).
    # ActionRequest/ActionResult wrap the same executor.execute() call this
    # record's own action/simsland_response fields already come from.
    llm_decision: Optional[LLMDecision] = None
    validated_decision: Optional[ValidatedDecision] = None
    action_request: Optional[ActionRequest] = None
    action_result: Optional[ActionResult] = None

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


class CognitionEngine:
    def __init__(self, sim: SimulationClient, llm: LLMClient, settings: Optional[Settings] = None,
                 registry: Optional[Registry] = None, generator: Optional[OptionGenerator] = None,
                 sessions: Optional[SessionManager] = None,
                 situations: Optional[SituationRegistry] = None):
        self.sim = sim
        self.llm = llm
        self.settings = settings or Settings()
        self.resolver = Resolver(registry or build_default_registry())
        self.generator = generator or OptionGenerator()
        self.sessions = sessions or SessionManager()
        self.situations = situations if situations is not None else default_registry()

    def _freeform_probability(self, char_id: str, res: Resolution) -> float:
        """Per-character probability of using freeform action mode.

        Precedence: character.identity.freeform_action_probability (if present)
        -> MW_FREEFORM_PROBABILITIES map entry -> MW_FREEFORM_PROBABILITY default.
        """
        ident = res.get("character.identity") or {}
        for key in ("freeform_action_probability", "freeform_probability"):
            if key in ident and ident[key] is not None:
                try:
                    return max(0.0, min(1.0, float(ident[key])))
                except (TypeError, ValueError):
                    pass
        # Lazy import to avoid config cycles at module import time.
        from ..config import parse_probability_map
        overrides = parse_probability_map(self.settings.freeform_action_probabilities)
        if char_id in overrides:
            return overrides[char_id]
        return max(0.0, min(1.0, float(self.settings.freeform_action_probability)))

    async def prepare(self, char_id: str, wake_reason: Optional[str] = None,
                      profile: Optional[str] = None, commit: bool = False) -> Prepared:
        """Everything up to (not including) the LLM call. `commit=False` (previews)
        leaves situation cooldowns untouched."""
        profile = profile or prompts.profile_for(wake_reason)
        types = sorted(set(prompts.PROFILES[profile]) | set(self.situations.required_data()))
        res = await self.resolver.resolve(types, self.sim, char_id)
        if "character.identity" in res.errors:
            raise RuntimeError(f"cannot decide for {char_id}: {res.errors['character.identity']}")
        session = self.sessions.get(char_id)
        snapshot = compile_snapshot(res, session.digest())
        env = res.get("environment.current") or {}
        compiled = self.situations.select(
            char_id, DecisionContext(res), wake_reason or env.get("wake_reason"),
            env.get("wake_payload"), env.get("tick"), commit=commit)
        options = compiled.options if compiled else self._without_recent_repeats(
            session, self.generator.generate(res), env.get("tick"))
        if not compiled and all(o.kind == "idle" for o in options):
            # Nothing to act on: offer real things to do rather than a bare "nothing".
            # Prefer an intention-driven agenda when the character has intentions;
            # otherwise fall back to a quiet moment.
            intentions = res.get("character.intentions") or []
            force_id = "cognition.idle_agenda" if intentions else "cognition.quiet_moment"
            compiled = self.situations.select(
                char_id, DecisionContext(res), wake_reason or env.get("wake_reason"),
                env.get("wake_payload"), env.get("tick"), commit=False,
                force=force_id) or compiled
            if not compiled and force_id != "cognition.quiet_moment":
                compiled = self.situations.select(
                    char_id, DecisionContext(res), wake_reason or env.get("wake_reason"),
                    env.get("wake_payload"), env.get("tick"), commit=False,
                    force="cognition.quiet_moment") or compiled
            if compiled:
                options = compiled.options
        situation_prompt = None
        if compiled:
            from ..contracts.reactions import RenderedOption
            situation_prompt = SituationPrompt(
                situation_id=compiled.situation.id,
                character_id=char_id,
                narrative=compiled.description,
                options=tuple(RenderedOption(id=o.id, description=o.description, available=True)
                              for o in options),
            )
        return Prepared(char_id, wake_reason, profile, res, snapshot, options,
                        prompts.build_messages(snapshot, options,
                                               compiled.description if compiled else None),
                        tick=env.get("tick"), situation=compiled, situation_prompt=situation_prompt)

    @staticmethod
    def _without_recent_repeats(session, options: List[Option], tick: Optional[int]) -> List[Option]:
        """Don't re-offer a confrontation/ask the character already made within
        the last hour -- otherwise the same rule re-fires on every wake and
        someone tells the same person they're frustrated every few minutes."""
        if tick is None:
            return options
        recent = {c["option_id"] for c in session.recent_choices
                  if c.get("tick") is not None and tick - c["tick"] < REPEAT_COOLDOWN_TICKS}
        kept = [o for o in options if not (o.kind == "social" and o.speech and o.id in recent)]
        return kept or options

    async def decide(self, char_id: str, wake_reason: Optional[str] = None,
                     dry_run: Optional[bool] = None, profile: Optional[str] = None) -> DecisionRecord:
        started = time.monotonic()
        dry = self.settings.dry_run if dry_run is None else dry_run
        p = await self.prepare(char_id, wake_reason, profile, commit=not dry)
        prob = self._freeform_probability(char_id, p.resolution)
        use_freeform = prob > 0 and (prob >= 1.0 or random.random() < prob)
        if use_freeform:
            p.mode = "freeform"
            p.messages = prompts.build_freeform_messages(
                p.snapshot, p.options,
                p.situation.description if p.situation else None)
        rec = DecisionRecord(
            char_id=char_id, wake_reason=wake_reason, profile=p.profile, waves=p.resolution.waves,
            errors=p.resolution.errors, options=[o.public() for o in p.options], prompt=p.messages,
            situation_id=p.situation.situation.id if p.situation else None,
            unresolved=[{"option": o, "reason": r}
                        for o, r in (p.situation.unresolved if p.situation else [])],
            mode=p.mode, freeform_probability=prob)

        choice = await self._choose(p, rec)
        result = await executor.execute(self.sim, char_id, choice, wake_reason, dry_run=dry)
        rec.executed = result.executed
        rec.action = result.decision["action"]
        rec.thought, rec.speech = choice.thought, choice.speech
        rec.problems = result.problems
        if result.problems:
            log.warning("%s: refused to send %s (%s)", char_id, choice.option.id, "; ".join(result.problems))
        rec.simsland_response = result.response or None

        tick = (result.response or {}).get("tick")
        if result.executed:
            self.sessions.get(char_id).record_choice(
                choice.option.id, choice.option.description, tick, choice.thought)

        # Real Spec A objects for this same decision (contracts/decisions.py)
        # -- built from the already-validated Choice/ExecutionResult, not a
        # second decision or a second validation pass. situation_instance_id
        # falls back to the candidate id when there's no real situation
        # (the generic rule-based menu, spec's own "background candidates"
        # path) -- a full SituationInstance lifecycle (spec section 60,
        # CREATED->PRESENTED->...->COMPLETED) is a further layer on top of
        # this, deliberately not built this pass; see module docstring.
        situation_instance_id = (
            p.situation.candidate.candidate_id if p.situation and p.situation.candidate
            else f"{char_id}:{tick or p.tick or 0}:generic_menu"
        )
        decision_id = f"decision:{char_id}:{tick or p.tick or 0}:{choice.option.id}"
        rec.llm_decision = LLMDecision(choice=choice.option.id, thought=choice.thought, speech=choice.speech)
        rec.validated_decision = ValidatedDecision(
            decision_id=decision_id, character_id=char_id, situation_instance_id=situation_instance_id,
            option_id=choice.option.id, thought=choice.thought, speech=choice.speech, validated=True,
        )
        rec.action_request = ActionRequest(
            action_id=decision_id, character_id=char_id, situation_instance_id=situation_instance_id,
            option_id=choice.option.id, action_key=(result.decision.get("action") or {}).get("type", "none"),
            target_character_id=(result.decision.get("action") or {}).get("target"),
            parameters=dict(result.decision.get("action") or {}), requested_tick=p.tick or 0,
        )
        rec.action_result = ActionResult(
            action_id=decision_id, success=result.executed and not result.problems,
            tick_started=p.tick or 0, tick_completed=tick,
            observable_result=result.response or {},
            failure_code=("ACTION_REJECTED" if result.problems else None),
            failure_reason="; ".join(result.problems) if result.problems else None,
        )

        rec.elapsed_ms = int((time.monotonic() - started) * 1000)
        rec.finished_at = time.time()
        return rec

    def _fallback_choice(self, p: Prepared) -> Choice:
        """Last-resort pick when the LLM never returns a valid choice.

        Prefer the option that best fits the character's current needs,
        intentions, and mood rather than a static menu order.
        """
        body = (p.res.get("character.needs") or {}).get("body") or {}
        mood = ((p.res.get("character.mood") or {}).get("emotion") or "").lower()
        intentions = p.res.get("character.intentions") or []
        intent_types = {(i.get("type") or "").lower() for i in intentions}
        intent_reasons = " ".join((i.get("reason") or "").lower() for i in intentions)

        def score(opt: Option) -> tuple:
            s = float(opt.priority)
            oid = opt.id.lower()
            desc = opt.description.lower()
            outcome = opt.outcome or {}
            action_type = (outcome.get("type") or "").lower()

            # Needs: boost options that address the most pressing body state.
            hunger = body.get("hunger") or 0
            fatigue = body.get("fatigue") or 0
            bladder = body.get("bladder") or 0
            hydration = body.get("hydration")
            if opt.kind == "need":
                if oid in ("eat_at_home",) or action_type == "eat" or "eat" in oid:
                    s += hunger
                if oid in ("go_to_sleep", "sit_and_rest") or action_type in ("sleep", "sit_down"):
                    s += fatigue * (1.2 if "sleep" in oid or action_type == "sleep" else 0.8)
                if oid == "use_bathroom":
                    s += bladder * 1.3
                if oid == "get_water":
                    s += max(0, 100 - (hydration if hydration is not None else 100))

            # Intentions: prefer options that clearly serve an active intention.
            for t in intent_types:
                if not t:
                    continue
                t_head = t.split(":")[0]
                if t in oid or t_head in oid or t_head in desc:
                    s += 25
                    break
            if intent_reasons:
                for token in ("eat", "sleep", "bathroom", "drink", "work", "chat", "talk", "clean"):
                    if token in intent_reasons and token in (oid + " " + desc):
                        s += 10
                        break

            # Mood: nudge toward options that fit the character's emotional state.
            social = opt.kind == "social" or action_type in ("speak", "socialize", "dismiss_conversation")
            if mood in {"lonely", "sad", "depressed", "bored"} and social and action_type != "dismiss_conversation":
                s += 15
            if mood in {"angry", "stressed", "anxious", "overwhelmed"}:
                if oid.startswith("do_nothing") or "rest" in oid or "sit" in oid:
                    s += 15
                if social and "frustrated" in oid:
                    s += 10
            if mood in {"tired", "exhausted", "sleepy"} and ("sleep" in oid or "rest" in oid):
                s += 20
            if mood in {"happy", "playful", "excited"} and social and action_type != "dismiss_conversation":
                s += 10

            # Prefer a real action over pure idling when something matters.
            if outcome is None and opt.kind != "idle":
                s -= 5
            return (s, opt.priority)

        if not p.options:
            return Choice(option=Option(id="do_nothing", description="Do nothing for now.", outcome=None, kind="idle"), via="fallback")
        best = max(p.options, key=score)
        return Choice(option=best, via="fallback")

    async def _choose(self, p: Prepared, rec: DecisionRecord) -> Choice:
        if p.mode == "freeform":
            messages = list(p.messages)
            for _ in range(MAX_ATTEMPTS):
                raw = await self._llm_freeform(messages)
                rec.replies.append(raw)
                try:
                    choice = parse_freeform_choice(raw)
                except ChoiceRejected as e:
                    rec.rejections.append(str(e))
                    messages = messages + [
                        {"role": "assistant", "content": raw},
                        {"role": "user", "content": (
                            f"That reply was rejected: {e}. Reply with ONLY a JSON object like "
                            "{\"action\": {\"type\": \"interact\", \"target\": \"<id>\", \"reason\": \"...\"}, "
                            "\"thought\": \"...\"}. Use action null if no action.")},
                    ]
                    continue
                rec.choice_id, rec.via = choice.option.id, "freeform"
                return choice
            # Freeform failed; fall back to character-aware menu option.
            choice = self._fallback_choice(p)
            rec.choice_id, rec.via, rec.fallback = choice.option.id, "fallback", True
            return choice

        if len(p.options) == 1:  # nothing to decide; skip the model call
            rec.choice_id, rec.via = p.options[0].id, "only_option"
            return Choice(option=p.options[0], via="only_option")

        ids = [o.id for o in p.options]
        messages = list(p.messages)
        for _ in range(MAX_ATTEMPTS):
            raw = await self.llm.choose(messages, ids)
            rec.replies.append(raw)
            try:
                choice = parse_choice(raw, p.options)
            except ChoiceRejected as e:
                rec.rejections.append(str(e))
                messages = messages + [{"role": "assistant", "content": raw},
                                       prompts.correction_message(str(e), p.options)]
                continue
            rec.choice_id, rec.via = choice.option.id, choice.via
            return choice

        # The model never produced a valid selection. Degrade to the most
        # character-appropriate option rather than letting them stall.
        choice = self._fallback_choice(p)
        rec.choice_id, rec.via, rec.fallback = choice.option.id, "fallback", True
        return choice

    async def _llm_freeform(self, messages: List[Dict[str, str]]) -> str:
        fn = getattr(self.llm, "choose_freeform", None)
        if callable(fn):
            return await fn(messages)
        # Backward compat: use normal choose with a permissive dummy option list.
        return await self.llm.choose(messages, ["freeform_action"])
