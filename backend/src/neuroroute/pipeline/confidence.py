"""[5] Confidence check: answer + step results + profile -> Confidence.

T-01.05 combines two-model agreement, verifier score, tool agreement,
grounding and logprobs into one reliability score (not a probability).

T-01.01: pass-through. Every answer scores 1.0 and nothing fails.
"""

from neuroroute.config import AppConfig
from neuroroute.pipeline.types import Confidence, StepResult, TaskProfile
from neuroroute.providers.registry import ProviderRegistry


class ConfidenceChecker:
    def __init__(self, config: AppConfig, registry: ProviderRegistry):
        self._config = config
        self._registry = registry  # for the second-opinion model (T-01.05)

    async def check(self, answer: str, steps: list[StepResult], profile: TaskProfile) -> Confidence:
        return Confidence(score=1.0, signals={"pass_through": 1.0})
