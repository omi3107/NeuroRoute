"""NeuroRoute: self-optimizing AI inference gateway."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("neuroroute")
except PackageNotFoundError:  # run from source without `uv sync` (e.g. PYTHONPATH=src)
    __version__ = "0.0.0+unknown"
