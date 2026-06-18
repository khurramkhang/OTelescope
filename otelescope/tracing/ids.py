"""Deterministic trace/span id derivation.

Hooks are separate short-lived processes, so we cannot rely on in-process
OpenTelemetry context propagation. Instead every id is derived from stable
keys, so the same logical entity always maps to the same id across hook
invocations:

  trace_id  (128-bit) = hash(session_id)
  span_id   (64-bit)  = hash(session_id + ":" + span_key)

span_key examples:
  session            -> "session"
  turn               -> "turn:<n>"
  tool invocation    -> "tool:<tool_use_id>"
  subagent run       -> "subagent:<agent_type>:<start_ns>"
"""
from __future__ import annotations
import hashlib


def _h(data: str, nbytes: int) -> int:
    digest = hashlib.sha256(data.encode("utf-8")).digest()[:nbytes]
    val = int.from_bytes(digest, "big")
    return val or 1  # 0 is invalid in OTel


def trace_id(session_id: str) -> int:
    return _h(f"otelescope/trace/{session_id}", 16)


def span_id(session_id: str, span_key: str) -> int:
    return _h(f"otelescope/span/{session_id}/{span_key}", 8)


def hex_trace(tid: int) -> str:
    return format(tid, "032x")


def hex_span(sid: int) -> str:
    return format(sid, "016x")
