# syntax=docker/dockerfile:1
# Production backend image (T-09.01). Build from backend/:
#   docker build -t neuroroute-backend .                  # the app (last stage)
#   docker build --target test -t neuroroute-test .       # same deps + dev tools + tests
# Secrets are NOT in the image (.env is in .dockerignore): pass them at run time
# (docker run --env-file ../.env ..., or the Render dashboard).
#
# Model files (D80, D81): baked from backend/models/ when present, so boot downloads
# nothing. In a Git build (Render) the estimator comes via Git LFS (D81); an
# un-pulled LFS pointer is dropped below. Missing estimator -> startup warning, rules + judge only. Missing
# re-ranker -> fetched here from public Hugging Face (so a Git-only build, like
# Render's, still has it); if that fails too, Cohere-only / RRF order at run time.

ARG PYTHON_IMAGE=python:3.12-slim

# --- base: Python + ffmpeg + non-root user (shared by every stage) -----------
FROM ${PYTHON_IMAGE} AS base
# ffmpeg: converts uploaded audio to 16 kHz mono WAV for Whisper (T-04.04).
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
# Render/HF-style hosts run fine as uid 1000.
RUN useradd -m -u 1000 app
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# --- builder: venv (no dev deps) + model files -------------------------------
FROM base AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
# Dependencies first (cached layer), then the code. Editable install on purpose:
# the code finds config/ and models/ relative to /app/src.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY config ./config
COPY src ./src
RUN uv sync --frozen --no-dev
# Bake models. The bind mount sees the build context without failing when
# models/ is absent (a fresh Git checkout has no models/: it is gitignored).
COPY scripts/download_models.py ./scripts/download_models.py
RUN --mount=type=bind,source=.,target=/ctx \
    mkdir -p models \
    && for d in estimator ms-marco-MiniLM-L-6-v2; do \
         if [ -d "/ctx/models/$d" ]; then cp -r "/ctx/models/$d" models/; echo "baked models/$d"; \
         else echo "WARNING: models/$d not in build context"; fi; \
       done \
    && if [ -f models/estimator/model.onnx ] && head -c 100 models/estimator/model.onnx | grep -q git-lfs; then \
         echo "WARNING: estimator is a Git LFS pointer, not the model (LFS not pulled); dropped"; \
         rm -rf models/estimator; fi \
    && (python scripts/download_models.py \
        || echo "WARNING: re-ranker download failed; local re-ranker fallback disabled") \
    && find models -name '*.part' -delete

# --- test: full pytest suite in the container (fake clients only, D25) -------
# Run:  docker run --rm -e TEST_DATABASE_URL=postgresql://neuroroute:neuroroute@host.docker.internal:5433/neuroroute \
#         -v "<repo>/eval:/eval:ro" -v "<repo>/backend:/backend:ro" neuroroute-test
# (The eval/tuning tools read the repo layout: <repo>/eval and <repo>/backend/{kb,config}.
# The code under test is still the image's /app.)
FROM builder AS test
RUN uv sync --frozen
COPY kb ./kb
COPY tests ./tests
CMD ["pytest", "-q", "-p", "no:cacheprovider"]

# --- runtime: what Render runs (default target = last stage) -----------------
FROM base AS runtime
COPY --from=builder --chown=app:app /app/.venv ./.venv
COPY --from=builder --chown=app:app /app/config ./config
COPY --from=builder --chown=app:app /app/src ./src
COPY --from=builder --chown=app:app /app/models ./models
USER app
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"7860\")}/health', timeout=4)" || exit 1
# Hosts like Render set $PORT; default 7860.
CMD ["sh", "-c", "exec uvicorn neuroroute.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
