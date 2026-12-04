"""[3] Planner: TaskProfile + app profile + budget -> Plan (the model/tool graph).

Pure function, no I/O. Builds plans only from approved node types.

T-01.01: always `generate(small)` -> `check`. T-01.04 adds routing on
complexity_score, verify for risky requests, Auto-mode budget from risk and app caps.
"""

from neuroroute.config import AppConfig, AppProfile
from neuroroute.pipeline.types import BudgetIn, Plan, PlanBudget, PlanNode, TaskProfile


class Planner:
    def __init__(self, config: AppConfig):
        self._config = config

    def plan(self, profile: TaskProfile, app: AppProfile, budget: BudgetIn | None) -> Plan:
        return Plan(
            nodes=[
                PlanNode(id="gen", type="generate", tier="small", reason="default: small model"),
                PlanNode(id="check", type="check", deps=["gen"], reason="score the answer"),
            ],
            budget=self._budget(profile, budget),
            reasons=["tracer plan: generate(small) -> check"],
        )

    def _budget(self, profile: TaskProfile, given: BudgetIn | None) -> PlanBudget:
        auto = self._config.auto_budget
        base = getattr(auto, profile.difficulty)
        given = given or BudgetIn()
        return PlanBudget(
            max_cost_usd=given.max_cost_usd or base.max_cost_usd,
            max_ms=given.max_ms or base.max_ms,
            max_steps=auto.max_steps,
        )
