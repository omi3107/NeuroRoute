# Backend image (simple version; the final one with baked models is T-09.01).
# Build from backend/:  docker build -t neuroroute-backend .
# Secrets are NOT in the image: pass them as env vars at run time
# (docker run --env-file ../.env ..., or HF Space "Secrets").
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv

# ffmpeg: converts uploaded audio to 16 kHz mono WAV for Whisper (T-04.04).
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \n    && rm -rf /var/lib/apt/lists/*

# HF Spaces runs containers as uid 1000.
RUN useradd -m -u 1000 app
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1

# Dependencies first (cached layer), then the code.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY config ./config
COPY src ./src
RUN uv sync --frozen --no-dev && chown -R app:app /app

USER app
EXPOSE 7860
# Hosts like Render set $PORT; default 7860.
CMD ["sh", "-c", "exec uvicorn neuroroute.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
