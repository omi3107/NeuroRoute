"""Startup key check: which configured providers have no API key.

A missing key does not stop the app (other providers still answer, and the
fallback chain skips the failing one), but it is logged loudly at startup so a
deploy with a forgotten Render env var is obvious in the logs.
"""

import logging

from neuroroute.config import AppConfig, Secrets

log = logging.getLogger("neuroroute.startup")

# Provider -> the env vars it needs (Secrets field names, upper-cased = env name).
PROVIDER_KEYS: dict[str, tuple[str, ...]] = {
    "gemini": ("gemini_api_key",),
    "groq": ("groq_api_key",),
    "openrouter": ("openrouter_api_key",),
    "nvidia_nim": ("nvidia_api_key",),
    "cloudflare": ("cloudflare_api_token", "cloudflare_account_id"),
}


def _providers(config: AppConfig) -> set[str]:
    used = set()
    for m in config.models:
        used.add(m.provider)
        used.update(b.provider for b in getattr(m, "backups", []) or [])
    return used


def missing_keys(config: AppConfig, secrets: Secrets) -> list[str]:
    """Env var names needed by configured providers but unset or blank."""
    missing = set()
    for provider in _providers(config):
        for field in PROVIDER_KEYS.get(provider, ()):
            if getattr(secrets, field) is None:  # Secrets turns blank into None
                missing.add(field.upper())
    return sorted(missing)


def warn_missing_keys(config: AppConfig, secrets: Secrets) -> list[str]:
    missing = missing_keys(config, secrets)
    if missing:
        log.warning(
            "missing API keys: %s; calls to those providers will fail and fall back",
            ", ".join(missing),
        )
    return missing
