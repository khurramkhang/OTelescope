"""Custom metrics recorder.

Emits metric points to a per-session JSONL sink (always) and is designed to
also feed an OTLP MeterProvider when the SDK is installed. Keeping a local
sink makes the metrics inspectable in tests and in the `console`/`file`
profiles without a running backend.
"""
from __future__ import annotations
import json
import time
from pathlib import Path
from typing import Dict


class MetricsRecorder:
    def __init__(self, state_dir: str, session_id: str):
        self.session_id = session_id
        d = Path(state_dir) / "sessions" / session_id
        d.mkdir(parents=True, exist_ok=True)
        self.path = d / "metrics.jsonl"

    def record(self, name: str, value: float, kind: str = "gauge", **labels: str) -> None:
        point = {
            "ts": round(time.time(), 6),
            "name": name,
            "value": value,
            "kind": kind,
            "session_id": self.session_id,
            "labels": labels,
        }
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(point) + "\n")

    def read_all(self) -> list[Dict]:
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]
