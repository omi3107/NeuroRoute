"""Manual smoke check: one real call per configured model. NOT part of pytest.

Uses real free-tier quota (a few tokens). Run from backend/:
    uv run python scripts/smoke_providers.py
Prints model, reply, tokens, latency and shadow cost. Never prints keys.
"""

import asyncio
import sys

from neuroroute.config import Secrets, load_config
from neuroroute.cost import shadow_cost
from neuroroute.providers.base import Message, ProviderError
from neuroroute.providers.registry import build_registry


async def main() -> int:
    config = load_config()
    registry = build_registry(config, Secrets())
    prompt = [Message("user", "Reply with exactly one word: OK")]
    failed = 0
    for m in config.models:
        try:
            res = await registry.model(m.id).generate(prompt, max_tokens=256, timeout=90)
        except ProviderError as e:
            failed += 1
            print(f"FAIL {m.id}: {type(e).__name__}: {e}")
            continue
        cost = shadow_cost(config, m.id, res.tokens_in, res.tokens_out)
        print(
            f"OK   {m.id}: {res.text.strip()[:40]!r} | in {res.tokens_in} out {res.tokens_out}"
            f" | {res.latency_ms:.0f} ms | ~${cost.usd:.6f} (estimate)"
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
