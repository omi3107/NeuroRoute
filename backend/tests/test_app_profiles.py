"""App profiles applied (T-05.01): each app's quality bar, cost cap, latency target
and safety level change the plan, budget, verify rule and pass mark."""

import pytest
import yaml
from fastapi.testclient import TestClient

from neuroroute.config import DEFAULT_CONFIG_PATH, ConfigError, load_config
from neuroroute.pipeline.confidence import threshold
from neuroroute.pipeline.planner import Planner, apply_app_profile
from neuroroute.pipeline.types import BudgetIn, TaskProfile
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_db_app

RISKY = "Can I take paracetamol 650 mg with fever while pregnant?"


def _plan(config, profile, app, budget=None):
    app_profile = config.apps[app]
    return Planner(config).plan(apply_app_profile(profile, app_profile), app_profile, budget)


def _post(config, reg, body):
    with TestClient(no_db_app(config, reg)) as client:
        return client.post("/v1/infer", json=body)


# --- safety level ------------------------------------------------------------------


def test_child_safety_verifies_every_answer(config):
    out = apply_app_profile(TaskProfile(), config.apps["venturexr_tutor"])
    assert out.needs_verification is True
    assert any("child" in r for r in out.reasons)


def test_standard_safety_leaves_profile_unchanged(config):
    profile = TaskProfile(reasons=["x"])
    assert apply_app_profile(profile, config.apps["support_bot"]) == profile


def test_child_safety_risky_question_starts_on_large_model(config):
    plan = _plan(config, TaskProfile(risk="high", needs_verification=True), "venturexr_tutor")
    gen = next(n for n in plan.nodes if n.type == "generate")
    assert gen.tier == "large"
    assert "child" in gen.reason


def test_child_safety_low_risk_question_keeps_complexity_tier(config):
    plan = _plan(config, TaskProfile(), "venturexr_tutor")
    gen = next(n for n in plan.nodes if n.type == "generate")
    assert gen.tier == "small"
    assert [n.type for n in plan.nodes] == ["generate", "verify", "check"]


# --- budget caps -------------------------------------------------------------------


def test_latency_target_caps_auto_time_budget(config):
    app = config.apps["ar_assistant"]  # 2000 ms < hard auto 15000 ms
    plan = _plan(config, TaskProfile(difficulty="hard"), "ar_assistant")
    assert plan.budget.max_ms == app.latency_target_ms
    assert any("latency target" in r for r in plan.reasons)


def test_auto_budget_under_caps_is_untouched(config):
    easy = config.auto_budget.easy
    plan = _plan(config, TaskProfile(), "venturexr_tutor")
    assert (plan.budget.max_cost_usd, plan.budget.max_ms) == (easy.max_cost_usd, easy.max_ms)
    assert not any("capped" in r for r in plan.reasons)


def test_caller_budget_over_app_caps_is_clamped(config):
    app = config.apps["support_bot"]
    given = BudgetIn(max_cost_usd=1.0, max_ms=600_000)
    plan = _plan(config, TaskProfile(), "support_bot", budget=given)
    assert plan.budget.max_cost_usd == app.cost_cap_usd
    assert plan.budget.max_ms == app.latency_target_ms
    assert sum("capped by Support bot" in r for r in plan.reasons) == 2


def test_caller_budget_under_app_caps_is_kept(config):
    given = BudgetIn(max_cost_usd=0.001, max_ms=900)
    plan = _plan(config, TaskProfile(difficulty="hard"), "support_bot", budget=given)
    assert (plan.budget.max_cost_usd, plan.budget.max_ms) == (0.001, 900)
    assert sum("from caller" in r for r in plan.reasons) == 2


def test_caller_budget_equal_to_cap_is_not_called_capped(config):
    app = config.apps["support_bot"]
    given = BudgetIn(max_cost_usd=app.cost_cap_usd, max_ms=app.latency_target_ms)
    plan = _plan(config, TaskProfile(), "support_bot", budget=given)
    assert not any("capped" in r for r in plan.reasons)


@pytest.mark.parametrize("app", ["ar_assistant", "venturexr_tutor", "support_bot"])
@pytest.mark.parametrize("difficulty", ["easy", "medium", "hard"])
@pytest.mark.parametrize("risk", ["low", "high"])
def test_auto_budget_never_exceeds_app_caps(config, app, difficulty, risk):
    caps = config.apps[app]
    b = _plan(config, TaskProfile(difficulty=difficulty, risk=risk), app).budget
    assert b.max_cost_usd <= caps.cost_cap_usd
    assert b.max_ms <= caps.latency_target_ms


# --- quality bar -------------------------------------------------------------------


def test_quality_bar_raises_low_risk_pass_mark(config):
    tutor, ar = config.apps["venturexr_tutor"], config.apps["ar_assistant"]
    low = TaskProfile(risk="low")
    assert threshold(config, low, tutor) == tutor.quality_bar  # 0.85 > low 0.70
    assert threshold(config, low, ar) == config.thresholds.low


# --- config validation -------------------------------------------------------------


def _good() -> dict:
    return yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("quality_bar", 1.5),
        ("cost_cap_usd", 0),
        ("latency_target_ms", -1),
        ("safety_level", "lax"),
    ],
)
def test_invalid_profile_field_names_app_and_field(tmp_path, field, bad):
    data = _good()
    data["apps"]["support_bot"][field] = bad
    p = tmp_path / "cfg.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match=f"apps.support_bot.{field}"):
        load_config(p)


def test_missing_profile_field_is_rejected(tmp_path):
    data = _good()
    del data["apps"]["support_bot"]["cost_cap_usd"]
    p = tmp_path / "cfg.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match="apps.support_bot.cost_cap_usd"):
        load_config(p)


def test_no_apps_is_rejected(tmp_path):
    data = _good()
    data["apps"] = {}
    p = tmp_path / "cfg.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match="apps"):
        load_config(p)


# --- API: two apps, same question ---------------------------------------------------


def _risky_registry(config):
    small, medium, large = (config.tiers[t] for t in ("small", "medium", "large"))
    return fake_registry(
        config,
        {
            small: ["Paracetamol is generally considered safe in pregnancy at normal doses."],
            medium: ["Yes, at normal doses paracetamol is considered safe."],
            large: ["SCORE: 9\nREASON: matches standard guidance."],
        },
        default="SCORE: 9\nREASON: ok",
    )


def test_tutor_and_support_bot_take_different_paths_for_same_risky_question(config):
    tutor = _post(config, _risky_registry(config), {"app_id": "venturexr_tutor", "text": RISKY})
    bot = _post(config, _risky_registry(config), {"app_id": "support_bot", "text": RISKY})
    assert tutor.status_code == bot.status_code == 200
    t_plan, b_plan = tutor.json()["trace"]["plans"][0], bot.json()["trace"]["plans"][0]

    def gen_tier(plan):
        return next(n["tier"] for n in plan["nodes"] if n["type"] == "generate")

    assert gen_tier(t_plan) == "large"
    assert gen_tier(b_plan) == "small"
    assert "child safety" in next(n["reason"] for n in t_plan["nodes"] if n["type"] == "generate")
    for plan in (t_plan, b_plan):  # both risky -> both verified
        assert [n["type"] for n in plan["nodes"]][-2:] == ["verify", "check"]


@pytest.mark.parametrize("app_id", ["venturexr_tutor", "support_bot"])
def test_trace_names_the_app_profile_used(config, registry, app_id):
    r = _post(config, registry, {"app_id": app_id, "text": "Capital of France?"})
    app = config.apps[app_id]
    assert r.json()["trace"]["app"] == {
        "app_id": app_id,
        "name": app.name,
        "quality_bar": app.quality_bar,
        "cost_cap_usd": app.cost_cap_usd,
        "latency_target_ms": app.latency_target_ms,
        "safety_level": app.safety_level,
    }


def test_stream_sends_app_profile_event(config, registry):
    with TestClient(no_db_app(config, registry)) as client:
        body = {"app_id": "support_bot", "text": "hi"}
        with client.stream("POST", "/v1/infer/stream", json=body) as r:
            text = "".join(r.iter_text())
    assert "event: app" in text and "support_bot" in text


@pytest.mark.parametrize("app_id", ["nope", "", "SUPPORT_BOT", " support_bot"])
def test_unknown_app_id_is_4xx_and_no_model_called(config, app_id):
    reg = fake_registry(config)
    r = _post(config, reg, {"app_id": app_id, "text": "hi"})
    assert 400 <= r.status_code < 500
    assert all(not reg.model(m.id).calls for m in config.models)


def test_missing_app_id_is_422(config, registry):
    r = _post(config, registry, {"text": "hi"})
    assert r.status_code == 422
