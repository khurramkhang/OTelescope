"""Structured JSON logging with trace correlation.

Every line is a single JSON object including session/trace/span ids when
known, so logs join cleanly with traces in any backend.
"""
from __future__ import annotations
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional


class StructuredLogger:
    def __init__(self, state_dir: str, session_id: Optional[str] = None):
        self.session_id = session_id
        self.path = Path(state_dir) / "logs"
        try:
            self.path.mkdir(parents=True, exist_ok=True)
            self._sink = open(self.path / "otelescope.log", "a", encoding="utf-8")
        except Exception:
            self._sink = None

    def log(self, level: str, msg: str, *, trace_id: str = "", span_id: str = "", **fields: Any) -> None:
        record: Dict[str, Any] = {
            "ts": round(time.time(), 6),
            "level": level,
            "logger": "otelescope",
            "msg": msg,
            "session_id": self.session_id or "",
            "trace_id": trace_id,
            "span_id": span_id,
        }
        record.update(fields)
        line = json.dumps(record, default=str)
        if self._sink:
            try:
                self._sink.write(line + "\n")
                self._sink.flush()
            except Exception:
                pass
        if os.environ.get("OTELESCOPE_LOG_STDERR"):
            print(line, file=sys.stderr)

    def info(self, msg: str, **k: Any) -> None: self.log("INFO", msg, **k)
    def warning(self, msg: str, **k: Any) -> None: self.log("WARNING", msg, **k)
    def error(self, msg: str, **k: Any) -> None: self.log("ERROR", msg, **k)
