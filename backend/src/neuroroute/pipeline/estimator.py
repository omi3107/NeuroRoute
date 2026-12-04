"""[2] Estimator: NormalizedRequest -> TaskProfile (how hard, how risky, what's needed).

Layers, in order: rules (T-01.03) -> classifier (SPEC-07) -> LLM judge when
`estimator_confidence` is low (T-01.07). The planner only sees the profile.

T-01.01: stub. Every request is an easy, low-risk QA.
"""

from neuroroute.config import AppConfig
from neuroroute.pipeline.types import NormalizedRequest, TaskProfile
from neuroroute.providers.registry import ProviderRegistry


class Estimator:
    def __init__(self, config: AppConfig, registry: ProviderRegistry | None = None):
        self._config = config
        self._registry = registry  # for the LLM judge (T-01.07)

    async def estimate(self, req: NormalizedRequest) -> TaskProfile:
        return self._rules(req)

    def _rules(self, req: NormalizedRequest) -> TaskProfile:
        return TaskProfile(reasons=["stub estimator: treated as easy, low-risk QA"])
