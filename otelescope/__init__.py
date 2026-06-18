"""Otelescope — AI observability for Claude Code via OpenTelemetry."""
__version__ = "0.1.0"
from .config import Config, load_config
from .switch import is_enabled
__all__ = ["Config", "load_config", "is_enabled", "__version__"]
