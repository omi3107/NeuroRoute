from pathlib import Path

import pytest
import yaml

from neuroroute.config import DEFAULT_CONFIG_PATH, ConfigError, load_config


def _write(tmp_path: Path, data) -> Path:
    p = tmp_path / "cfg.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


def _good() -> dict:
    return yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))


def test_default_config_loads_into_typed_objects():
    cfg = load_config()
    assert cfg.tiers["small"] == "nvidia/nemotron-3.5-lightning-30b-a3b"  # NIM (D67)
    assert cfg.model(cfg.tiers["small"]).provider == "nvidia_nim"
    assert cfg.model(cfg.tiers["large"]).provider == "groq"
    assert cfg.thresholds.high > cfg.thresholds.low
    assert set(cfg.apps) == {"ar_assistant", "venturexr_tutor", "support_bot"}
    assert cfg.limits.text_chars > 0


def test_small_tier_is_cheaper_than_large():
    """Routing down must save money: small costs no more than large (D60)."""
    cfg = load_config()
    small, large = cfg.model(cfg.tiers["small"]), cfg.model(cfg.tiers["large"])
    assert small.price_in_per_1m <= large.price_in_per_1m
    assert small.price_out_per_1m <= large.price_out_per_1m
    assert small.price_out_per_1m > 0  # shadow price set, not the free-tier 0


def test_helpers_and_checkers_avoid_the_thinking_small_model():
    """D60: helpers must not think first (tight token caps). D84: the small tier
    (Nemotron Lightning, thinking off) is the helper: cheapest, no thinking phase."""
    from neuroroute.pipeline.models import other_family

    cfg = load_config()
    assert cfg.helper == cfg.tiers["small"] and cfg.model(cfg.helper).thinking is False
    for m in cfg.models:
        if m.skill == "general" and not m.fallback_only:
            for prefer in ("cheapest", "strongest"):
                picked = other_family(cfg, m.id, prefer=prefer)
                assert picked.checker and picked.family != m.family


def test_helper_defaults_to_small_tier(tmp_path):
    data = _good()
    data.pop("helper_model")
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    cfg = load_config(p)
    assert cfg.helper == cfg.tiers["small"]


@pytest.mark.parametrize(
    "value,match",
    [("nope/model", "unknown model"), ("nvidia/nemotron-3-ultra-550b-a55b:free", "fallback_only")],
)
def test_bad_helper_model_rejected(tmp_path, value, match):
    data = _good()
    data["helper_model"] = value
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match=match):
        load_config(p)


def test_adding_a_model_is_only_a_yaml_edit(tmp_path):
    data = _good()
    data["models"].append(
        {
            "id": "new-model",
            "provider": "openrouter",
            "tier": "medium",
            "skill": "code",
            "family": "other",
            "price_in_per_1m": 1.0,
            "price_out_per_1m": 2.0,
        }
    )
    data["fallbacks"]["medium"].append("new-model")
    cfg = load_config(_write(tmp_path, data))
    assert cfg.model("new-model").skill == "code"


def test_wrong_type_names_the_field(tmp_path):
    data = _good()
    data["models"][0]["price_in_per_1m"] = "cheap"
    with pytest.raises(ConfigError, match=r"models\.0\.price_in_per_1m"):
        load_config(_write(tmp_path, data))


def test_typo_key_is_rejected(tmp_path):
    data = _good()
    data["thresholds"]["hihg"] = 0.9
    with pytest.raises(ConfigError, match=r"thresholds\.hihg"):
        load_config(_write(tmp_path, data))


def test_missing_section_names_the_field(tmp_path):
    data = _good()
    del data["limits"]
    with pytest.raises(ConfigError, match="limits"):
        load_config(_write(tmp_path, data))


def test_tier_pointing_at_unknown_model_fails(tmp_path):
    data = _good()
    data["tiers"]["medium"] = "no-such-model"
    with pytest.raises(ConfigError, match=r"tiers\.medium.*no-such-model"):
        load_config(_write(tmp_path, data))


def test_not_yaml_and_missing_file_fail_clearly(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("models: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(bad)
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path / "missing.yaml")


# --- Edge cases (SPEC-00 review) ---


def test_low_threshold_above_high_is_rejected(tmp_path):
    data = _good()
    data["thresholds"] = {"low": 0.9, "high": 0.5}
    with pytest.raises(ConfigError, match="thresholds"):
        load_config(_write(tmp_path, data))


@pytest.mark.parametrize("bad", [float("inf"), float("nan")])
def test_infinite_or_nan_price_is_rejected(tmp_path, bad):
    data = _good()
    data["models"][0]["price_out_per_1m"] = bad
    with pytest.raises(ConfigError, match=r"models\.0\.price_out_per_1m"):
        load_config(_write(tmp_path, data))


def test_blank_model_id_is_rejected(tmp_path):
    data = _good()
    data["models"][0]["id"] = "  "
    with pytest.raises(ConfigError, match=r"models\.0\.id"):
        load_config(_write(tmp_path, data))


def test_non_utf8_file_is_a_config_error(tmp_path):
    bad = tmp_path / "latin1.yaml"
    bad.write_bytes("models: caf\xe9".encode("latin-1"))
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(bad)


def test_secrets_strip_whitespace_and_blank_means_unset():
    from neuroroute.config import Secrets

    s = Secrets(_env_file=None, groq_api_key="  key\n", gemini_api_key="   ")
    assert s.groq_api_key.get_secret_value() == "key"
    assert s.gemini_api_key is None


def test_cors_origins_ignore_trailing_slash():
    from neuroroute.config import Secrets

    s = Secrets(_env_file=None, cors_origins=" https://a.vercel.app/ ,https://b.dev")
    assert s.cors_origin_list() == ["https://a.vercel.app", "https://b.dev"]
