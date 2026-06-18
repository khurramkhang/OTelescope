"""PII / secret redaction applied to span attributes before export."""
from __future__ import annotations
import re
from typing import Any, Dict, List

_PATTERNS = {
    "api_keys": [
        re.compile(r"sk-[A-Za-z0-9]{16,}"),
        re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[=:]\s*\S+"),
        re.compile(r"AKIA[0-9A-Z]{16}"),
        re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    ],
    "emails": [re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")],
    "absolute_paths": [re.compile(r"(/Users/|/home/|C:\\Users\\)[^\s\"']+")],
    "env_values": [re.compile(r"(?i)(AWS|GCP|AZURE|OPENAI|ANTHROPIC)_[A-Z_]+=\S+")],
}
_MASK = "[REDACTED]"


class Redactor:
    def __init__(self, enabled: bool = True, rules: List[str] | None = None):
        self.enabled = enabled
        self.rules = rules or list(_PATTERNS.keys())

    def _scrub(self, text: str) -> str:
        for rule in self.rules:
            for pat in _PATTERNS.get(rule, []):
                text = pat.sub(_MASK, text)
        return text

    def value(self, v: Any) -> Any:
        if not self.enabled:
            return v
        if isinstance(v, str):
            return self._scrub(v)
        if isinstance(v, dict):
            return {k: self.value(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [self.value(x) for x in v]
        return v

    def attrs(self, d: Dict[str, Any]) -> Dict[str, Any]:
        return {k: self.value(v) for k, v in d.items()}
