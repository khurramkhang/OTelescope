"""Agent Health Score (0-100).

A weighted blend of error rate, retry rate, timeout rate, and cost efficiency.
Emitted as a session gauge so dashboards can alert on degradation.
"""
from __future__ import annotations
from dataclasses import dataclass


@dataclass
class HealthInputs:
    tool_calls: int = 0
    errors: int = 0
    retries: int = 0
    timeouts: int = 0
    successful_turns: int = 0
    session_usd: float = 0.0


def health_score(h: HealthInputs) -> float:
    calls = max(h.tool_calls, 1)
    error_rate = h.errors / calls
    retry_rate = h.retries / calls
    timeout_rate = h.timeouts / calls
    # cost penalty: gentle, only bites past $1 / successful turn
    cost_per_turn = h.session_usd / max(h.successful_turns, 1)
    cost_penalty = min(cost_per_turn / 1.0, 1.0) * 0.1
    score = 100.0 * (1 - (0.5 * error_rate + 0.25 * retry_rate + 0.15 * timeout_rate) - cost_penalty)
    return round(max(0.0, min(100.0, score)), 1)
