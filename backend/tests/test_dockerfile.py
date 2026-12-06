"""T-09.01: static guards on the production image recipe (no Docker needed).

The real build + boot checks are in scripts/check_image.sh; these catch the
mistakes that are easy to make in an edit: secrets in the context, running as
root, model files not baked, a download at boot.
"""

import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
DOCKERFILE = BACKEND / "Dockerfile"
DOCKERIGNORE = BACKEND / ".dockerignore"

pytestmark = pytest.mark.skipif(
    not DOCKERFILE.is_file(), reason="Dockerfile not here (e.g. inside the test image)"
)


def _stages() -> dict[str, str]:
    """Stage name -> its lines, from `FROM x AS name`."""
    out: dict[str, str] = {}
    name = None
    for line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        if m := re.match(r"FROM\s+\S+\s+AS\s+(\w+)", line, re.I):
            name = m.group(1)
            out[name] = ""
        elif name:
            out[name] += line + "\n"
    return out


def test_env_files_never_in_build_context():
    ignored = DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
    for pattern in (".env", ".env.*", "**/.env", "**/.env.*"):
        assert pattern in ignored


def test_no_secret_values_baked_in():
    text = DOCKERFILE.read_text(encoding="utf-8")
    secret = r"^\s*(ENV|ARG)\s+\S*(KEY|TOKEN|SECRET|PASSWORD|DATABASE_URL)"
    assert not re.search(secret, text, re.M | re.I)
    assert "--env-file" not in "".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def test_runtime_is_last_stage_and_runs_as_non_root():
    stages = _stages()
    assert list(stages)[-1] == "runtime"  # default target = what Render builds
    users = re.findall(r"^USER\s+(\S+)", stages["runtime"], re.M)
    assert users and users[-1] not in ("root", "0")


def test_runtime_ships_models_but_not_tests_or_dev_tools():
    runtime = _stages()["runtime"]
    assert "/app/models ./models" in runtime
    assert "tests" not in runtime and "uv sync" not in runtime and "kb" not in runtime


def test_model_bake_tolerates_missing_files():
    builder = _stages()["builder"]
    assert "--mount=type=bind" in builder  # no COPY models/ (fails when absent)
    assert re.search(r"if \[ -d \"/ctx/models/\$d\" \]", builder)
    assert '|| echo "WARNING' in builder  # failed download does not fail the build
    # Git LFS not pulled -> a ~130-byte pointer file, not a model: dropped with a warning
    assert "grep -q git-lfs" in builder and "rm -rf models/estimator" in builder


def test_boot_downloads_nothing():
    cmd = [ln for ln in _stages()["runtime"].splitlines() if ln.startswith("CMD")]
    assert len(cmd) == 1 and "uvicorn" in cmd[0] and "download" not in cmd[0]
