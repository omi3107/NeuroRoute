"""[6] Controller: good enough? -> Stop | Replan(new plan, reason) | BudgetStop.

Pure function (no I/O). In order:
1. confidence passed its pass mark → **Stop**.
2. budget used up (cost, time or number of plans tried) → **BudgetStop**: the
   pipeline returns the best answer so far with `low_confidence = true`.
   Time is a target, money is a limit (D79): an answer below its pass mark may
   go past the *time* budget up to `overrun_cap` x; only an answer below the
   quality floor may also go past the *cost* budget (D64). Never past the plan
   limit.
3. **Targeted re-plan:** the failed signal picks the fix (rule table, D29).
   A rule whose node isn't built yet falls through to step 4.
4. **Default ladder** from config (small → medium → medium+retrieve → large →
   large+verify): the next rung that is stronger than the current plan.
   Rungs needing unbuilt nodes are skipped.
5. Nothing stronger left → **Stop** (the answer stays flagged low confidence).
"""

from dataclasses import dataclass

from neuroroute.config import AppConfig, AppProfile, Tier
from neuroroute.pipeline.models import TIER_RANK
from neuroroute.pipeline.planner import Extra, Planner
from neuroroute.pipeline.types import (
    BudgetStop,
    Confidence,
    Decision,
    Plan,
    Replan,
    Stop,
    TaskProfile,
    Usage,
)

TIERS: list[Tier] = ["small", "medium", "large"]
EXTRA_NODE: dict[str, str] = {
    "retrieve": "retrieve",
    "verify": "verify",
    "web_search": "tool:web_search",
}


# Fixes that re-run the same tier: tried once per request, then the ladder.
SAME_TIER_FIXES = {
    "grounding_failed": "retrieve again",
    "tool_disagreement": "rerun the tool",
}


@dataclass(frozen=True)
class Rung:
    """One ladder step, e.g. 'medium+retrieve' -> Rung('medium', {'retrieve'})."""

    tier: Tier
    extras: frozenset[Extra]

    @classmethod
    def parse(cls, text: str) -> "Rung":
        tier, *extras = text.split("+")
        if tier not in TIERS or any(e not in EXTRA_NODE for e in extras):
            raise ValueError(f"bad ladder step '{text}' (use tier[+retrieve][+verify])")
        return cls(tier, frozenset(extras))  # type: ignore[arg-type]

    def __str__(self) -> str:
        return "+".join([self.tier, *sorted(self.extras)])


def plan_rung(plan: Plan) -> Rung:
    """Where a plan sits on the ladder: its generate tier + extra nodes it has."""
    tier: Tier = next(n.tier for n in plan.nodes if n.type == "generate" and n.tier)
    extras: set[Extra] = set()
    for n in plan.nodes:
        if n.type == "retrieve" and not n.optional:  # a KB lookup isn't a ladder extra
            extras.add("retrieve")
        elif n.type == "verify":
            extras.add("verify")
        elif n.type == "tool" and n.tool == "web_search":
            extras.add("web_search")
    return Rung(tier, frozenset(extras))


class Controller:
    def __init__(self, config: AppConfig, planner: Planner):
        self._config = config
        self._planner = planner
        self._ladder = [Rung.parse(r) for r in config.ladder]

    def decide(
        self,
        confidence: Confidence,
        profile: TaskProfile,
        app: AppProfile,
        plan: Plan,
        usage: Usage,
        tried: frozenset[str] = frozenset(),
        has_answer: bool = True,
    ) -> Decision:
        """`tried` = failed signals earlier re-plans of this request already handled.
        A same-tier fix (rerun the tool, retrieve again) is tried once; if the same
        signal fails again, the default ladder takes over instead of looping."""
        if confidence.passed:
            return Stop(
                reason=f"confidence {confidence.score:.2f} ≥ {confidence.threshold:.2f} → stop"
            )

        budget = plan.budget
        if usage.plans >= budget.max_steps:
            return BudgetStop(reason=f"tried {usage.plans} plans (max {budget.max_steps}) → stop")
        auto = self._config.auto_budget
        if not has_answer:
            # No answer at all yet: a stronger plan is better than an error, so the
            # cost / time budget doesn't stop it (max_steps still does). Smoke run
            # 6 Dec: a slow empty first try used the easy budget -> request failed.
            return self._escalate(confidence, profile, plan, tried, "no answer yet → past budget; ")
        # Here the answer already failed its pass mark. D79 (train1: 52 of 54
        # budget stops were time, 11 of them wrong answers): a wrong fast answer is
        # worse than a right one a few seconds later, so time may overrun for any
        # failing answer; cost only below the quality floor (money is a hard limit).
        floor = confidence.score < auto.quality_floor
        cost_cap = auto.overrun_cap if floor else 1.0
        time_cap = auto.overrun_cap
        if usage.cost_usd_est >= budget.max_cost_usd * cost_cap:
            capped = f" ({cost_cap:g}× for an answer below the quality floor)" if floor else ""
            return BudgetStop(
                reason=f"spent ${usage.cost_usd_est:.6f} of ${budget.max_cost_usd:g} budget"
                f"{capped} → stop"
            )
        # Live 7 Dec: the verifier graded a maths answer wrong (2, not 14) but the
        # easy 3 s budget stopped the run. A wrong-answer verdict is the clearest
        # failure we have: time doesn't stop that escalation (money still does).
        verifier_says_wrong = confidence.failed_signal == "verifier_low"
        if usage.ms >= budget.max_ms * time_cap and not verifier_says_wrong:
            return BudgetStop(
                reason=f"took {usage.ms:.0f} ms of {budget.max_ms} ms budget "
                f"({time_cap:g}× for an answer below its pass mark) → stop"
            )
        notes = []
        if usage.ms >= budget.max_ms * time_cap:
            notes.append("verifier says wrong → over time budget allowed")
        elif usage.ms >= budget.max_ms:
            notes.append(f"over time budget allowed (up to {time_cap:g}×)")
        if usage.cost_usd_est >= budget.max_cost_usd:
            notes.append(
                f"below quality floor {auto.quality_floor:g} → over cost budget allowed "
                f"(up to {cost_cap:g}×)"
            )
        overrun = (
            f"confidence {confidence.score:.2f} below pass mark → {'; '.join(notes)}; "
            if notes
            else ""
        )

        return self._escalate(confidence, profile, plan, tried, overrun)

    def _escalate(
        self,
        confidence: Confidence,
        profile: TaskProfile,
        plan: Plan,
        tried: frozenset[str],
        note: str,
    ) -> Decision:
        """Next plan: a targeted fix for the failed signal, else the next ladder rung."""
        low = f"{note}confidence {confidence.score:.2f} < {confidence.threshold:.2f}"
        current = plan_rung(plan)
        targeted, fell_through = self._targeted(
            confidence.failed_signal, current, tried, self_contained=profile.task == "calc"
        )
        if targeted is not None:
            tier, extras, fix = targeted
            reason = f"{low}; {fix}"
            return Replan(
                plan=self._planner.escalate(profile, plan, tier, extras, reason), reason=reason
            )

        prefix = f"{low}; " + (f"{fell_through} → " if fell_through else "")
        nxt, skipped = self._next_rung(current)
        notes = "".join(f"{s}; " for s in skipped)
        if nxt is None:
            return Stop(reason=f"{prefix}{notes}no stronger plan left → stop with best answer")
        extras = set(current.extras | nxt.extras)
        reason = f"{prefix}{notes}default ladder: {current} → {nxt}"
        return Replan(
            plan=self._planner.escalate(profile, plan, nxt.tier, extras, reason), reason=reason
        )

    def _targeted(
        self,
        failed: str | None,
        current: Rung,
        tried: frozenset[str] = frozenset(),
        self_contained: bool = False,
    ) -> tuple[tuple[Tier, set[Extra], str] | None, str]:
        """Rule table. Returns ((tier, extras, fix) or None, fall-through note)."""
        extras = set(current.extras)
        can = self._planner.can_run
        if failed in SAME_TIER_FIXES and failed in tried:
            return None, f"{SAME_TIER_FIXES[failed]} already tried once"
        if failed == "disagreement":
            rank = TIER_RANK[current.tier]
            if rank < len(TIERS) - 1:
                bigger = TIERS[rank + 1]
                return (
                    bigger,
                    extras,
                    f"models disagree → bigger model {current.tier} → {bigger}",
                ), ""
            return None, "models disagree but already on the large model"
        if failed == "non_answer":
            rank = TIER_RANK[current.tier]
            if rank < len(TIERS) - 1:
                bigger = TIERS[rank + 1]
                return (
                    bigger,
                    extras,
                    f"model didn't answer → bigger model {current.tier} → {bigger}",
                ), ""
            return None, "model didn't answer but already on the large model"
        if failed == "grounding_failed":
            if can("retrieve"):
                return (
                    current.tier,
                    extras | {"retrieve"},
                    "claim not in the docs → retrieved again",
                ), ""
            return None, "grounding failed but 'retrieve' not built yet"
        if failed == "tool_disagreement":
            if can("tool"):
                return (current.tier, extras, "tool result disagrees → rerun the tool"), ""
            return None, "tool disagrees but 'tool' not built yet"
        if failed == "verifier_low" and self_contained:
            # A maths word problem has all its facts in the question: web search
            # only finds the dataset page (live 7 Dec). Reasoning needs a bigger model.
            rank = TIER_RANK[current.tier]
            if rank < len(TIERS) - 1:
                bigger = TIERS[rank + 1]
                return (
                    bigger,
                    extras,
                    f"verifier says wrong on a self-contained problem → bigger model "
                    f"{current.tier} → {bigger}",
                ), ""
            return None, "verifier unhappy but already on the large model"
        if failed == "verifier_low":
            if "web_search" in current.extras:
                return None, "verifier still unhappy after web search"
            if can("tool:web_search"):
                return (
                    current.tier,
                    extras | {"web_search"},
                    "verifier flags missing evidence → add web search",
                ), ""
            return None, "verifier unhappy but 'tool' (web search) not built yet"
        return None, ""  # no specific cause → default ladder

    def _next_rung(self, current: Rung) -> tuple[Rung | None, list[str]]:
        """First ladder rung stronger than `current` whose nodes can run."""
        skipped: list[str] = []
        for rung in self._ladder:
            stronger = TIER_RANK[rung.tier] > TIER_RANK[current.tier] or (
                rung.tier == current.tier and not rung.extras <= current.extras
            )
            if not stronger or TIER_RANK[rung.tier] < TIER_RANK[current.tier]:
                continue
            missing = [e for e in rung.extras if not self._planner.can_run(EXTRA_NODE[e])]
            if missing:
                skipped.append(
                    f"ladder step {rung} needs '{EXTRA_NODE[missing[0]]}' (not built yet)"
                )
                continue
            return rung, skipped
        return None, skipped
