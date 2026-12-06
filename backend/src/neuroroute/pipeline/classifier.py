"""Fine-tuned classifier as an estimator layer (SPEC-07, T-07.03; D2, D23, D29).

Sits between the rules and the LLM judge. A ModernBERT multi-head model
(trained in training/, exported to ONNX) runs on CPU with onnxruntime and gives
calibrated probabilities per head:

- complexity_score = 0*p(easy) + 0.5*p(medium) + 1*p(hard)  (expected difficulty)
- estimator_confidence = top difficulty probability (temperature-scaled)
- task / needs_tool / needs_retrieval / risk from their heads

Rules keep their hard signals (a keyword or a file is evidence):
- modality tasks (vision_qa, doc_qa) and code stay;
- a rules clock / web_search need stays;
- risk only goes up.

When the classifier is sure, the judge (next layer) is skipped, so judge calls
get rare. Missing model files -> warning at startup, layer off (rules + judge).
"""

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Protocol

from neuroroute.config import AppConfig, ClassifierConfig
from neuroroute.pipeline.estimator import difficulty_for
from neuroroute.pipeline.types import NormalizedRequest, StepResult, TaskProfile

__all__ = ["ClassifierConfig", "ClassifierLayer", "OnnxClassifier", "build_layer"]

log = logging.getLogger("neuroroute.classifier")
BACKEND_DIR = Path(__file__).resolve().parents[3]
DIFFICULTY_WEIGHTS = (0.0, 0.5, 1.0)  # easy, medium, hard
RULE_TASKS = {"vision_qa", "doc_qa", "code"}  # rules saw a file / code shape: keep
RULE_TOOLS = {"clock", "web_search"}  # rules saw a time / fresh-info keyword: keep
FILES = ("model.onnx", "tokenizer.json", "heads.json")


class Classifier(Protocol):
    def predict(self, text: str) -> dict[str, list[float]]:
        """Probabilities per head, in heads.json class order."""
        ...


def complexity_score(p_difficulty: list[float]) -> float:
    return sum(w * p for w, p in zip(DIFFICULTY_WEIGHTS, p_difficulty, strict=True))


def confidence(p_difficulty: list[float]) -> float:
    return max(p_difficulty)


class OnnxClassifier:
    """model.onnx + tokenizer.json + heads.json (written by training/ nr_train.export)."""

    def __init__(self, model_dir: Path):
        import numpy as np
        import onnxruntime as ort  # heavy: only when the classifier is on
        from tokenizers import Tokenizer

        self._np = np
        meta = json.loads((model_dir / "heads.json").read_text(encoding="utf-8"))
        self.heads: dict[str, list] = meta["heads"]
        self._temps = meta.get("temperatures") or {}
        validate_heads(self.heads, self._temps)  # bad file -> load fails -> rules + judge
        self._tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self._tok.enable_truncation(meta.get("max_len", 256))
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        # No pre-packed weight copies: ~60 MB less RAM, same outputs and speed
        # (measured in the T-09.01 image; Render free has 512 MB, D79).
        opts.add_session_config_entry("session.disable_prepacking", "1")
        self._session = ort.InferenceSession(
            str(model_dir / "model.onnx"), opts, providers=["CPUExecutionProvider"]
        )

    def predict(self, text: str) -> dict[str, list[float]]:
        np = self._np
        enc = self._tok.encode(text)
        feed = {
            "input_ids": np.array([enc.ids], dtype=np.int64),
            "attention_mask": np.array([enc.attention_mask], dtype=np.int64),
        }
        outs = self._session.run(list(self.heads), feed)
        result = {}
        for head, logits in zip(self.heads, outs, strict=True):
            z = logits[0] / float(self._temps.get(head, 1.0))
            e = np.exp(z - z.max())
            result[head] = [float(x) for x in e / e.sum()]
        return result


class ClassifierLayer:
    """EstimatorLayer: classifier probabilities refine the rules profile."""

    def __init__(self, config: AppConfig, classifier: Classifier, heads: dict | None = None):
        self._config = config
        self._clf = classifier
        self._heads = heads or getattr(classifier, "heads", None) or _default_heads()

    async def refine(
        self, req: NormalizedRequest, profile: TaskProfile
    ) -> tuple[TaskProfile, list[StepResult]]:
        if not req.text.strip():
            return profile, []
        start = time.perf_counter()
        try:
            p = await asyncio.to_thread(self._clf.predict, req.text)
            ms = (time.perf_counter() - start) * 1000
            return self._merge(profile, p, ms), []
        except Exception as e:  # noqa: BLE001 - a broken model must never break a request
            # Rules confidence is over-confident (D76): confidence 0 lets the judge decide.
            note = f"classifier failed ({type(e).__name__}: {e}) → rules profile, judge decides"
            return profile.model_copy(
                update={"reasons": [*profile.reasons, note], "estimator_confidence": 0.0}
            ), []

    def _top(self, p: dict[str, list[float]], head: str):
        probs, classes = p[head], self._heads[head]
        if len(probs) != len(classes):
            raise ValueError(f"{head}: {len(probs)} probabilities for {len(classes)} classes")
        return classes[max(range(len(probs)), key=probs.__getitem__)]

    def _merge(self, rules: TaskProfile, p: dict[str, list[float]], ms: float) -> TaskProfile:
        score = round(complexity_score(p["difficulty"]), 2)
        conf = round(confidence(p["difficulty"]), 2)
        difficulty = difficulty_for(score, self._config)
        task = rules.task if rules.task in RULE_TASKS else self._top(p, "task")
        if task in RULE_TASKS and rules.task not in RULE_TASKS:
            task = rules.task  # no file / code shape: the classifier can't claim one
        tool = rules.needs_tool if rules.needs_tool in RULE_TOOLS else self._top(p, "needs_tool")
        risk = "high" if "high" in (rules.risk, self._top(p, "risk")) else "low"
        retrieval = bool(self._top(p, "needs_retrieval"))

        changes = [f"complexity {rules.complexity_score:.2f} → {score:.2f} ({difficulty})"]
        for name, old, new in (
            ("task", rules.task, task),
            ("tool", rules.needs_tool, tool),
            ("risk", rules.risk, risk),
            ("needs_retrieval", rules.needs_retrieval, retrieval),
        ):
            if old != new:
                changes.append(f"{name} {old} → {new}")
        changes.append(f"confidence {rules.estimator_confidence:.2f} → {conf:.2f}")
        reasons = [*rules.reasons, f"classifier ({ms:.0f} ms): " + ", ".join(changes)]
        needs_verification = risk == "high"
        if needs_verification and not rules.needs_verification:
            reasons.append("risk=high (classifier) → needs_verification")
        return rules.model_copy(
            update={
                "task": task,
                "complexity_score": score,
                "difficulty": difficulty,
                "risk": risk,
                "needs_verification": needs_verification,
                "needs_retrieval": retrieval,
                "needs_tool": tool,
                "needs_code": task == "code",
                "estimator_confidence": conf,
                "reasons": reasons,
            }
        )


def _default_heads() -> dict[str, list]:
    from typing import get_args

    def vocab(field):
        return list(get_args(TaskProfile.model_fields[field].annotation))

    return {
        "difficulty": vocab("difficulty"),
        "risk": vocab("risk"),
        "needs_retrieval": [False, True],
        "needs_tool": vocab("needs_tool"),
        "task": vocab("task"),
    }


def validate_heads(heads: dict[str, list], temps: dict[str, float]) -> None:
    """heads.json must list exactly the TaskProfile classes, in training order
    (nr_train.data uses the same Literals), and temperatures must be > 0."""
    want = _default_heads()
    if heads != want:
        raise ValueError(f"heads.json does not match TaskProfile: {heads} != {want}")
    if bad := {h: t for h, t in temps.items() if not float(t) > 0}:
        raise ValueError(f"temperatures must be > 0: {bad}")


def model_dir(cfg: ClassifierConfig) -> Path:
    d = Path(cfg.model_dir)
    return d if d.is_absolute() else BACKEND_DIR / d


def build_layer(config: AppConfig) -> ClassifierLayer | None:
    """The classifier layer, or None (flag off, or model missing -> warning)."""
    cfg = config.estimator.classifier
    if cfg is None:
        return None
    d = model_dir(cfg)
    if missing := [f for f in FILES if not (d / f).is_file()]:
        log.warning(
            "estimator classifier not loaded: %s missing in %s; using rules + judge only",
            ", ".join(missing),
            d,
        )
        return None
    try:
        return ClassifierLayer(config, OnnxClassifier(d))
    except Exception as e:  # noqa: BLE001
        log.warning("estimator classifier failed to load (%s); using rules + judge only", e)
        return None
