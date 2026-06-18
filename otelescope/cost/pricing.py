"""Pricing table loader + cost math."""
from __future__ import annotations
from pathlib import Path
from typing import Dict

try:
    import yaml
except Exception:
    yaml = None

_DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "pricing.yaml"


class Pricing:
    def __init__(self, table: Dict, fallback: str = "estimate"):
        self.default = table.get("default", {"input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_write": 3.75})
        self.models = table.get("models", {})
        self.fallback = fallback

    @classmethod
    def load(cls, path: str = "", fallback: str = "estimate") -> "Pricing":
        p = Path(path) if path else _DEFAULT_PATH
        table = {}
        if yaml is not None and p.exists():
            table = yaml.safe_load(p.read_text()) or {}
        return cls(table, fallback)

    def rate(self, model: str) -> Dict[str, float]:
        return self.models.get(model, self.default)

    def cost_usd(self, model: str, usage: Dict[str, int]) -> tuple[float, bool]:
        """Return (usd, estimated?). estimated=True if model not in table."""
        known = model in self.models
        if not known and self.fallback == "zero":
            return 0.0, True
        r = self.rate(model)
        usd = (
            usage.get("input_tokens", 0) * r.get("input", 0)
            + usage.get("output_tokens", 0) * r.get("output", 0)
            + usage.get("cache_read_input_tokens", 0) * r.get("cache_read", 0)
            + usage.get("cache_creation_input_tokens", 0) * r.get("cache_write", 0)
        ) / 1_000_000.0
        return round(usd, 8), (not known)
