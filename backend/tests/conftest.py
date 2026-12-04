import pytest

from neuroroute.config import AppConfig, load_config
from neuroroute.providers.registry import ProviderRegistry, fake_registry


@pytest.fixture
def config() -> AppConfig:
    return load_config()


@pytest.fixture
def registry(config) -> ProviderRegistry:
    return fake_registry(config)
