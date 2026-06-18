"""The process Claude Code invokes: `otelescope hook <event>`.

Reads the hook JSON payload from stdin, checks the master switch, routes, and
ALWAYS exits 0 (fail-open) so observability can never break the agent.
"""
from __future__ import annotations
import json
import sys
import traceback
from typing import Optional

from ..config import load_config
from ..switch import is_enabled


def run(event_name: Optional[str] = None, raw: Optional[str] = None) -> int:
    try:
        cfg = load_config()
    except Exception:
        return 0
    if not is_enabled(cfg.enabled):
        return 0
    try:
        data = raw if raw is not None else sys.stdin.read()
        payload = json.loads(data) if data.strip() else {}
        if event_name and not payload.get("hook_event_name"):
            payload["hook_event_name"] = event_name
        from .router import Router
        Router(cfg, payload).handle()
    except Exception as exc:  # fail-open
        try:
            from ..logging import StructuredLogger
            StructuredLogger(cfg.state_dir).error("hook crashed (fail-open)",
                                                  error=str(exc), tb=traceback.format_exc())
        except Exception:
            pass
    return 0


def main() -> int:
    event = sys.argv[1] if len(sys.argv) > 1 else None
    return run(event)


if __name__ == "__main__":
    raise SystemExit(main())
