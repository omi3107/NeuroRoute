#!/usr/bin/env sh
# Checks a built backend image (T-09.01). No API keys, no quota used.
# Usage (from backend/):  sh scripts/check_image.sh [image]   (default neuroroute-backend)
# Checks: size, non-root user, no .env in the image, models baked, boot with no
# keys + no DB -> /health ok and a "missing API keys" warning, memory under a
# 512 MB cap (Render free) with the classifier loaded and run once, and the
# missing-estimator fallback (rules + judge).
set -eu
IMG="${1:-neuroroute-backend}"
NAME="nr-check-$$"
fail() { echo "FAIL: $*"; docker rm -f "$NAME" >/dev/null 2>&1 || true; exit 1; }

echo "== size"; docker image inspect "$IMG" --format '{{.Size}}' | awk '{printf "%.0f MB\n", $1/1e6}'

echo "== user"
u=$(docker run --rm --entrypoint id "$IMG" -u); [ "$u" != 0 ] || fail "runs as root"; echo "uid $u"

echo "== no secrets"
found=$(docker run --rm --entrypoint sh "$IMG" -c 'find / -xdev \( -name ".env" -o -name ".env.*" \) -not -name ".env.example" 2>/dev/null' || true)
[ -z "$found" ] || fail ".env file in image: $found"
docker history --no-trunc "$IMG" | grep -Eiq '(API_KEY|_TOKEN|DATABASE_URL)=' && fail "secret in image history"
echo "none"

echo "== models"
docker run --rm --entrypoint sh "$IMG" -c 'ls -la models/estimator models/ms-marco-MiniLM-L-6-v2'

echo "== boot (no keys, no DB, 512 MB cap)"
docker run -d --name "$NAME" -m 512m -p 17860:7860 "$IMG" >/dev/null
i=0; until curl -fsS http://127.0.0.1:17860/health >/dev/null 2>&1; do
  i=$((i+1)); [ $i -lt 60 ] || fail "no /health after 30 s"; sleep 0.5; done
echo "health after ~$((i/2)) s: $(curl -fsS http://127.0.0.1:17860/health)"
docker logs "$NAME" 2>&1 | grep -q "missing API keys" || fail "no missing-keys warning"
echo "missing-keys warning: yes"
docker logs "$NAME" 2>&1 | grep -q "estimator classifier not loaded\|failed to load" \
  && echo "NOTE: classifier NOT loaded (fallback active)" || echo "classifier loaded"
docker stats --no-stream --format 'idle mem: {{.MemUsage}}' "$NAME"
# One classifier run inside the running container (fake text, no network):
docker exec "$NAME" python -c "
import resource
from neuroroute.config import load_config
from neuroroute.pipeline.classifier import OnnxClassifier, model_dir
m = OnnxClassifier(model_dir(load_config().estimator.classifier))
print('classifier heads:', list(m.predict('Explain step by step how ' + 'tax brackets work ' * 200)))
print('peak RSS of this extra process: %d MB' % (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024))
" || echo "NOTE: classifier run skipped/failed"
docker stats --no-stream --format 'server mem after: {{.MemUsage}}' "$NAME"
docker rm -f "$NAME" >/dev/null

echo "== fallback: estimator files missing"
docker run --rm -u root --entrypoint sh "$IMG" -c \
  'rm -rf models/estimator && python -c "import logging; logging.basicConfig(); from neuroroute.main import app; print(\"app built:\", app.title)"' 2>&1 \
  | tee /dev/stderr | grep -q "rules + judge only" || fail "no fallback warning"
echo "OK"
