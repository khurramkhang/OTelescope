"""Transcript JSONL reconciler.

Claude Code records the conversation as JSON lines at `transcript_path`. Token
usage lives there (not in hook payloads), so this module is the source of
truth for cost. Each assistant message carries a `usage` block and `model`.

Subagent work is recorded as a *sidechain*. We tag each usage row with whether
it is part of a sidechain (isSidechain) and its timestamp, enabling either
sidechain-based or time-boxed attribution (see attribution.py).
"""
from __future__ import annotations
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, List, Optional


@dataclass
class UsageRow:
    ts: float                  # epoch seconds (best-effort)
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int
    is_sidechain: bool
    uuid: str = ""

    def usage_dict(self) -> dict:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_input_tokens": self.cache_read_input_tokens,
            "cache_creation_input_tokens": self.cache_creation_input_tokens,
        }


def _parse_ts(raw) -> float:
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        import datetime
        try:
            return datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
        except Exception:
            return 0.0
    return 0.0


def iter_rows(transcript_path: str) -> Iterator[UsageRow]:
    p = Path(transcript_path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        msg = obj.get("message", obj)
        usage = (msg or {}).get("usage")
        if not usage:
            continue
        yield UsageRow(
            ts=_parse_ts(obj.get("timestamp")),
            model=(msg.get("model") or obj.get("model") or "unknown"),
            input_tokens=int(usage.get("input_tokens", 0) or 0),
            output_tokens=int(usage.get("output_tokens", 0) or 0),
            cache_read_input_tokens=int(usage.get("cache_read_input_tokens", 0) or 0),
            cache_creation_input_tokens=int(usage.get("cache_creation_input_tokens", 0) or 0),
            is_sidechain=bool(obj.get("isSidechain", False)),
            uuid=str(obj.get("uuid", "")),
        )


def load_rows(transcript_path: str) -> List[UsageRow]:
    return list(iter_rows(transcript_path))
