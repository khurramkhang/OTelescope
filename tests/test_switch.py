import os
from otelescope.switch import is_enabled

def test_switch_env_overrides(monkeypatch):
    monkeypatch.delenv("OTELESCOPE_ENABLED", raising=False)
    assert is_enabled(True) is True
    assert is_enabled(False) is False
    monkeypatch.setenv("OTELESCOPE_ENABLED", "0")
    assert is_enabled(True) is False
    monkeypatch.setenv("OTELESCOPE_ENABLED", "true")
    assert is_enabled(False) is True
