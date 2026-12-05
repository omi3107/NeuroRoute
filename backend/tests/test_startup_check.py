import logging

from neuroroute.config import Secrets
from neuroroute.startup_check import missing_keys, warn_missing_keys

ALL_KEYS = dict(
    gemini_api_key="g",
    groq_api_key="q",
    openrouter_api_key="o",
    nvidia_api_key="n",
    cloudflare_api_token="c",
    cloudflare_account_id="a",
)


def _secrets(**over):
    return Secrets(_env_file=None, **{**ALL_KEYS, **over})


def test_all_keys_set_means_nothing_missing(config):
    assert missing_keys(config, _secrets()) == []


def test_missing_new_keys_are_named(config):
    s = Secrets(_env_file=None, gemini_api_key="g", groq_api_key="q", openrouter_api_key="o")
    assert {"NVIDIA_API_KEY", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"} <= set(
        missing_keys(config, s)
    )


def test_blank_or_whitespace_value_counts_as_missing(config):
    s = _secrets(nvidia_api_key="", cloudflare_account_id="   ")
    assert missing_keys(config, s) == ["CLOUDFLARE_ACCOUNT_ID", "NVIDIA_API_KEY"]


def test_missing_key_is_logged_without_values(config, caplog):
    with caplog.at_level(logging.WARNING, logger="neuroroute.startup"):
        warn_missing_keys(config, _secrets(cloudflare_api_token=None))
    assert "CLOUDFLARE_API_TOKEN" in caplog.text
    assert "secret" not in caplog.text.lower()


def test_app_starts_with_no_keys_and_warns(config, caplog):
    from fastapi.testclient import TestClient

    from neuroroute.main import create_app

    with caplog.at_level(logging.WARNING, logger="neuroroute.startup"):
        app = create_app(config, None, None, Secrets(_env_file=None))
    assert "NVIDIA_API_KEY" in caplog.text
    with TestClient(app) as c:
        assert c.get("/health").status_code == 200


def test_every_provider_has_a_key_entry():
    # A new provider must be added here too, or its missing key would go unreported.
    from typing import get_args

    from neuroroute.config import Provider
    from neuroroute.startup_check import PROVIDER_KEYS

    assert set(get_args(Provider)) == set(PROVIDER_KEYS)
