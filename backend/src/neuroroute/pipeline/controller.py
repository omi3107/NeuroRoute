"""[6] Controller: good enough? -> Stop | Replan(new plan, reason) | BudgetStop.

Pure function. T-01.06 adds the targeted re-plan rule table, the default
ladder and the budget / max-step stop.

T-01.01: always stops.
"""

from neuroroute.config import AppConfig, AppProfile
from neuroroute.pipeline.types import Confidence, Decision, Plan, Stop, TaskProfile, Usage


class Controller:
    def __init__(self, config: AppConfig):
        self._config = config

    def decide(
        self,
        confidence: Confidence,
        profile: TaskProfile,
        app: AppProfile,
        plan: Plan,
        usage: Usage,
    ) -> Decision:
        return Stop(reason=f"confidence {confidence.score:.2f}: stop")
