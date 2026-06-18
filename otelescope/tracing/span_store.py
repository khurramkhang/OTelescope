"""Per-session persisted span state + parent context stack.

Because each hook is its own process, the live span tree is persisted to
``<state_dir>/sessions/<session_id>/spans.json``. Each hook invocation loads
it, mutates it (open/close a span, push/pop the parent context), exports any
finished spans, and saves it back. A lightweight file lock guards concurrent
hook processes.
"""
from __future__ import annotations
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional


class SpanStore:
    def __init__(self, state_dir: str, session_id: str):
        self.session_id = session_id
        self.dir = Path(state_dir) / "sessions" / session_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "spans.json"
        self.lock_path = self.dir / "spans.lock"
        self.data: Dict[str, Any] = {"open": {}, "closed": [], "context": [], "meta": {}}

    # --- locking -------------------------------------------------------
    @contextmanager
    def _lock(self):
        deadline = time.time() + 5.0
        fd = None
        while time.time() < deadline:
            try:
                fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
                break
            except FileExistsError:
                time.sleep(0.02)
        try:
            yield
        finally:
            if fd is not None:
                os.close(fd)
                try:
                    os.unlink(self.lock_path)
                except OSError:
                    pass

    # --- persistence ---------------------------------------------------
    def load(self) -> None:
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text())
            except Exception:
                pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data))
        tmp.replace(self.path)

    # --- span lifecycle ------------------------------------------------
    def open_span(self, key: str, span: Dict[str, Any]) -> None:
        self.data["open"][key] = span

    def get_open(self, key: str) -> Optional[Dict[str, Any]]:
        return self.data["open"].get(key)

    def close_span(self, key: str) -> Optional[Dict[str, Any]]:
        span = self.data["open"].pop(key, None)
        if span is not None:
            self.data["closed"].append(span)
        return span

    def all_open(self) -> List[Dict[str, Any]]:
        return list(self.data["open"].values())

    # --- parent context stack -----------------------------------------
    def push_context(self, key: str) -> None:
        self.data["context"].append(key)

    def pop_context(self, key: str) -> None:
        ctx = self.data["context"]
        if key in ctx:
            # pop the most recent matching frame
            for i in range(len(ctx) - 1, -1, -1):
                if ctx[i] == key:
                    ctx.pop(i)
                    break

    def current_parent_key(self) -> Optional[str]:
        return self.data["context"][-1] if self.data["context"] else None

    def meta(self) -> Dict[str, Any]:
        return self.data["meta"]
