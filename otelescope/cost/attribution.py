"""Attribute token cost to the span tree.

Two strategies for per-subagent cost:
  - sidechain: sum usage rows flagged is_sidechain within the subagent window
  - timebox  : sum all usage rows whose timestamp falls inside [start, end]

We prefer sidechain rows when present (more precise); otherwise fall back to
time-boxing (accepted trade-off). Session and turn totals always use the full
row set.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .pricing import Pricing
from .transcript import UsageRow


@dataclass
class CostResult:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    usd: float = 0.0
    estimated: bool = False
    by_model: Dict[str, float] = field(default_factory=dict)

    def as_attrs(self, prefix: str = "otelescope.cost") -> Dict[str, float]:
        return {
            "gen_ai.usage.input_tokens": self.input_tokens,
            "gen_ai.usage.output_tokens": self.output_tokens,
            f"{prefix}.cache_read_tokens": self.cache_read_input_tokens,
            f"{prefix}.cache_write_tokens": self.cache_creation_input_tokens,
            f"{prefix}.usd": round(self.usd, 6),
            f"{prefix}.estimated": self.estimated,
        }


def _accumulate(rows: List[UsageRow], pricing: Pricing) -> CostResult:
    res = CostResult()
    for r in rows:
        res.input_tokens += r.input_tokens
        res.output_tokens += r.output_tokens
        res.cache_read_input_tokens += r.cache_read_input_tokens
        res.cache_creation_input_tokens += r.cache_creation_input_tokens
        usd, est = pricing.cost_usd(r.model, r.usage_dict())
        res.usd += usd
        res.estimated = res.estimated or est
        res.by_model[r.model] = round(res.by_model.get(r.model, 0.0) + usd, 8)
    res.usd = round(res.usd, 8)
    return res


def session_cost(rows: List[UsageRow], pricing: Pricing) -> CostResult:
    return _accumulate(rows, pricing)


def window_cost(rows: List[UsageRow], pricing: Pricing,
                start_ts: float, end_ts: float) -> CostResult:
    sel = [r for r in rows if r.ts and start_ts <= r.ts <= end_ts]
    return _accumulate(sel, pricing)


def subagent_cost(rows: List[UsageRow], pricing: Pricing,
                  start_ts: float, end_ts: float) -> tuple[CostResult, str]:
    """Returns (cost, strategy_used)."""
    side = [r for r in rows if r.is_sidechain and (not r.ts or start_ts <= r.ts <= end_ts)]
    if side:
        return _accumulate(side, pricing), "sidechain"
    return window_cost(rows, pricing, start_ts, end_ts), "timebox"
