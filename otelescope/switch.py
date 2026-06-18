"""The master enable/disable switch.

Resolution (first match wins):
  1. env OTELESCOPE_ENABLED = 0/1/true/false
  2. config.enabled
Disabled => the hook entrypoint and exporters become no-ops, so there is
zero overhead and nothing is written to disk.
"""
from __future__ import annotations
import os
from typing import Optional


def _coerce(val: str) -> Optional[bool]:
    v = val.strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    return None


def is_enabled(config_enabled: bool = True) -> bool:
    env = os.environ.get("OTELESCOPE_ENABLED")
    if env is not None:
        c = _coerce(env)
        if c is not None:
            return c
    return bool(config_enabled)
