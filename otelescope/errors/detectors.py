"""Heuristics that classify tool results into failure kinds.

All detectors are pure functions over hook payload fragments so they are easy
to unit-test. Hallucination detection is OPT-IN (config.detect_hallucinations)
and only ever emits a flag + confidence, never blocks.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

ERROR_KIND = "otelescope.error.kind"


@dataclass
class Finding:
    kind: str
    message: str
    confidence: float = 1.0
    attributes: Dict[str, Any] = None


def _response_text(tool_response: Any) -> str:
    if tool_response is None:
        return ""
    if isinstance(tool_response, str):
        return tool_response
    try:
        import json
        return json.dumps(tool_response)
    except Exception:
        return str(tool_response)


def detect_tool_failure(event_name: str, tool_response: Any) -> Optional[Finding]:
    if event_name == "PostToolUseFailure":
        return Finding("tool_failure", "PostToolUseFailure event", 1.0)
    text = _response_text(tool_response).lower()
    if isinstance(tool_response, dict):
        if tool_response.get("is_error") or tool_response.get("error"):
            return Finding("tool_failure", "tool_response.error set", 1.0)
        rc = tool_response.get("returncode", tool_response.get("exit_code"))
        if isinstance(rc, int) and rc != 0:
            return Finding("tool_failure", f"non-zero exit {rc}", 1.0)
    for marker in ("traceback (most recent call last)", "exception:", "fatal:", "command not found"):
        if marker in text:
            return Finding("unexpected_exception", f"marker: {marker}", 0.9)
    return None


def detect_timeout(duration_s: float, threshold_s: float) -> Optional[Finding]:
    if threshold_s and duration_s > threshold_s:
        return Finding("timeout", f"{duration_s:.1f}s > {threshold_s:.1f}s", 1.0,
                       {"otelescope.timeout.threshold_s": threshold_s})
    return None


def normalize_input(tool_input: Any) -> str:
    try:
        import json
        return json.dumps(tool_input, sort_keys=True)
    except Exception:
        return str(tool_input)


def detect_retry(tool_name: str, tool_input: Any, recent: List[Dict[str, Any]],
                 now_ts: float, window_s: float) -> Optional[Finding]:
    """`recent` is a list of {tool_name, input_sig, ts}. Returns a retry finding
    if an identical call happened inside the window."""
    sig = normalize_input(tool_input)
    count = sum(1 for r in recent
                if r.get("tool_name") == tool_name and r.get("input_sig") == sig
                and now_ts - r.get("ts", 0) <= window_s)
    if count >= 1:
        return Finding("retry", f"identical {tool_name} call x{count+1}", 1.0,
                       {"otelescope.retry.count": count})
    return None


def detect_invalid_output(tool_name: str, tool_response: Any,
                          validators: Dict[str, str] | None) -> Optional[Finding]:
    """validators maps tool_name -> regex the response text MUST match."""
    if not validators or tool_name not in validators:
        return None
    text = _response_text(tool_response)
    if not re.search(validators[tool_name], text):
        return Finding("invalid_output", f"{tool_name} failed validator", 0.8)
    return None


def detect_hallucination(tool_name: str, tool_input: Any,
                         seen_paths: set[str]) -> Optional[Finding]:
    """OPT-IN heuristic: an Edit/Write to a path never surfaced by a prior
    Glob/Grep/Read is *suspect* (editing a file the agent never grounded on).
    Flag only, never authoritative. Reads are excluded since reading a new path
    is how an agent legitimately discovers files."""
    if tool_name not in ("Edit", "Write", "MultiEdit"):
        return None
    path = None
    if isinstance(tool_input, dict):
        path = tool_input.get("file_path") or tool_input.get("path")
    if not path:
        return None
    if path not in seen_paths:
        return Finding("suspect_hallucination",
                       f"{tool_name} references unseen path {path}", 0.4,
                       {"otelescope.suspect.hallucination": True})
    return None
