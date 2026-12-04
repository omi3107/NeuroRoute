"""Shadow cost (D19): what a call *would* cost at the published paid price.

Free-tier calls cost us nothing, so this is always an estimate, labelled as such.
"""

from dataclasses import dataclass

from neuroroute.config import AppConfig


@dataclass(frozen=True)
class CostEstimate:
    usd: float
    model_id: str
    estimated: bool = True  # always True: never a real bill


def shadow_cost(config: AppConfig, model_id: str, tokens_in: int, tokens_out: int) -> CostEstimate:
    if tokens_in < 0 or tokens_out < 0:
        raise ValueError("token counts must be >= 0")
    m = config.model(model_id)
    usd = (tokens_in * m.price_in_per_1m + tokens_out * m.price_out_per_1m) / 1_000_000
    return CostEstimate(usd=usd, model_id=model_id)
