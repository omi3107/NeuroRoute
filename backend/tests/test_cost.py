import pytest

from neuroroute.config import AppConfig
from neuroroute.cost import shadow_cost


@pytest.fixture
def cfg() -> AppConfig:
    m = {"provider": "groq", "skill": "general", "family": "f"}
    return AppConfig.model_validate(
        {
            "models": [
                {
                    "id": "a",
                    "tier": "small",
                    "price_in_per_1m": 0.10,
                    "price_out_per_1m": 0.40,
                    **m,
                },
                {
                    "id": "b",
                    "tier": "medium",
                    "price_in_per_1m": 1.00,
                    "price_out_per_1m": 3.00,
                    **m,
                },
                {"id": "c", "tier": "large", "price_in_per_1m": 0.0, "price_out_per_1m": 0.0, **m},
            ],
            "embedding": {"model": "e", "dim": 8, "price_in_per_1m": 0.2},
            "tiers": {"small": "a", "medium": "b", "large": "c"},
            "fallbacks": {},
            "thresholds": {"low": 0.7, "high": 0.85},
            "complexity_cutoffs": {"medium": 0.3, "large": 0.7},
            "estimator": {"unsure_below": 0.6},
            "auto_budget": {
                "easy": {"max_cost_usd": 0.001, "max_ms": 1000},
                "medium": {"max_cost_usd": 0.01, "max_ms": 2000},
                "hard": {"max_cost_usd": 0.1, "max_ms": 3000},
                "high_risk_multiplier": 2,
                "max_steps": 3,
            },
            "ladder": ["small"],
            "limits": {
                "text_chars": 1,
                "image_mb": 1,
                "audio_seconds": 1,
                "document_mb": 1,
                "document_pages": 1,
                "code_lines": 1,
            },
            "apps": {
                "x": {
                    "name": "X",
                    "quality_bar": 0.7,
                    "cost_cap_usd": 0.01,
                    "latency_target_ms": 1,
                    "safety_level": "standard",
                    "rate_limit_per_min": 1,
                }
            },
        }
    )


@pytest.mark.parametrize(
    ("model", "tin", "tout", "usd"),
    [
        ("a", 1_000_000, 0, 0.10),  # 1M in at $0.10
        ("a", 0, 1_000_000, 0.40),  # 1M out at $0.40
        ("a", 1000, 500, 0.0003),  # 1000*0.1/1M + 500*0.4/1M = 0.0001 + 0.0002
        ("b", 2000, 1000, 0.005),  # 0.002 + 0.003
        ("c", 5000, 5000, 0.0),  # free model
        ("b", 0, 0, 0.0),
    ],
)
def test_shadow_cost_matches_hand_maths(cfg, model, tin, tout, usd):
    est = shadow_cost(cfg, model, tin, tout)
    assert est.usd == pytest.approx(usd)
    assert est.estimated is True


def test_unknown_model_and_negative_tokens_raise(cfg):
    with pytest.raises(KeyError):
        shadow_cost(cfg, "nope", 1, 1)
    with pytest.raises(ValueError):
        shadow_cost(cfg, "a", -1, 0)
