"""Warm-up for the live demo (T-09.02). Wakes the sleeping Render backend and
checks the Vercel frontend. No API keys, no model calls, no quota used.

Run before judging / a demo (stdlib only, so plain `python` works too):
    uv run python scripts/warmup.py
    python backend/scripts/warmup.py --api <url> --web <url>
Exit code 0 = backend healthy with DB ok and frontend up; 1 = something is down.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

API = "https://neuroroute-api-krx5.onrender.com"
WEB = "https://frontend-swart-xi-44.vercel.app"


def get(url: str, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": "neuroroute-warmup"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return 0, b""


def wait_health(api: str, max_wait: float) -> dict | None:
    """Poll /health until it answers (a cold start takes up to ~1 min)."""
    start = time.monotonic()
    while time.monotonic() - start < max_wait:
        status, body = get(f"{api}/health", timeout=30)
        if status == 200:
            try:
                return json.loads(body)
            except ValueError:
                return None
        time.sleep(3)
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--api", default=API)
    ap.add_argument("--web", default=WEB)
    ap.add_argument("--max-wait", type=float, default=120, help="seconds to wait for wake-up")
    a = ap.parse_args()

    t = time.monotonic()
    health = wait_health(a.api.rstrip("/"), a.max_wait)
    woke = time.monotonic() - t
    ok = bool(health) and health.get("status") == "ok" and health.get("db") == "ok"
    print(f"backend: {'OK' if ok else 'DOWN'} in {woke:.1f}s  {health}")

    t = time.monotonic()
    status, _ = get(a.web, timeout=30)
    print(f"frontend: HTTP {status} in {time.monotonic() - t:.1f}s")
    ok = ok and status == 200

    # A second /health shows the warm latency judges will see.
    t = time.monotonic()
    status, _ = get(f"{a.api.rstrip('/')}/health", timeout=30)
    print(f"backend warm /health: HTTP {status} in {(time.monotonic() - t) * 1000:.0f} ms")
    return 0 if ok and status == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
