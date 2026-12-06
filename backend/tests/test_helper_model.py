"""D60: short helper calls use `helper_model`, a model with no thinking phase
(tight token caps would come back empty). D84: that is now the small tier
(Nemotron Lightning, thinking off), the cheapest model."""

import re
from pathlib import Path

import neuroroute
from neuroroute.config import load_config
from neuroroute.pipeline.judge import JudgeLayer
from neuroroute.providers.fakes import FakeReply
from neuroroute.providers.registry import fake_registry
from neuroroute.rag.context_notes import ContextNoter
from tests.test_judge import REQ, UNSURE, _reply

SRC = Path(neuroroute.__file__).parent
HELPER_MODULES = [
    "pipeline/judge.py",
    "pipeline/confidence.py",
    "pipeline/grounding.py",
    "pipeline/executor.py",
    "rag/context_notes.py",
]


def _real():
    cfg = load_config()
    return cfg.model_copy(update={"cache": cfg.cache.model_copy(update={"enabled": False})})


async def test_estimator_judge_calls_helper():
    cfg = _real()
    assert cfg.model(cfg.helper).thinking is False  # D60/D84: no thinking phase
    reg = fake_registry(cfg, {cfg.helper: [FakeReply(_reply())]}, default=None)
    _, (step,) = await JudgeLayer(cfg, reg).refine(REQ, UNSURE)
    assert step.model_id == cfg.helper and step.error is None


def test_context_notes_use_helper(tmp_path):
    cfg = _real()
    noter = ContextNoter(cfg, fake_registry(cfg), tmp_path / "notes.sqlite")
    assert noter.model_id == cfg.helper


def test_no_helper_call_hardcodes_the_small_tier():
    """Helper sites read config.helper; only answers go to tiers[...]."""
    for rel in HELPER_MODULES:
        text = (SRC / rel).read_text(encoding="utf-8")
        assert not re.search(r'tiers\["small"\]', text), rel
