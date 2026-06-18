"""High-level span operations that orchestrate ids + store + exporter.

This is the bridge the hook router uses. It hides id derivation, parent
resolution, attribute mapping (OTel GenAI semantic conventions), and export.
"""
from __future__ import annotations
import time
from typing import Any, Dict, Optional

from . import ids
from .span_store import SpanStore
from .exporter import BaseExporter


def _now_ns() -> int:
    return time.time_ns()


class SpanService:
    def __init__(self, session_id: str, store: SpanStore, exporter: BaseExporter, redactor=None):
        self.session_id = session_id
        self.store = store
        self.exporter = exporter
        self.redactor = redactor
        self.trace_id = ids.trace_id(session_id)

    # --- helpers -------------------------------------------------------
    def _parent_id(self) -> Optional[int]:
        pkey = self.store.current_parent_key()
        if not pkey:
            return None
        return ids.span_id(self.session_id, pkey)

    def _mk(self, name: str, span_key: str, attrs: Dict[str, Any], parent_key: Optional[str]) -> Dict[str, Any]:
        parent_id = ids.span_id(self.session_id, parent_key) if parent_key else self._parent_id()
        if self.redactor:
            attrs = self.redactor.attrs(attrs)
        base = {
            "otelescope.session.id": self.session_id,
            "otelescope.trace.id": ids.hex_trace(self.trace_id),
            "service.name": "otelescope",
        }
        base.update(attrs)
        return {
            "name": name,
            "span_key": span_key,
            "span_id": ids.span_id(self.session_id, span_key),
            "parent_id": parent_id,
            "trace_id": self.trace_id,
            "start_ns": _now_ns(),
            "end_ns": None,
            "status": "UNSET",
            "status_message": "",
            "attributes": base,
            "events": [],
        }

    # --- lifecycle -----------------------------------------------------
    def open(self, name: str, span_key: str, attrs: Dict[str, Any] | None = None,
             parent_key: Optional[str] = None, make_current: bool = False,
             start_ns: Optional[int] = None) -> Dict[str, Any]:
        span = self._mk(name, span_key, attrs or {}, parent_key)
        if start_ns:
            span["start_ns"] = start_ns
        self.store.open_span(span_key, span)
        if make_current:
            self.store.push_context(span_key)
        return span

    def add_attrs(self, span_key: str, attrs: Dict[str, Any]) -> None:
        span = self.store.get_open(span_key)
        if span is None:
            return
        if self.redactor:
            attrs = self.redactor.attrs(attrs)
        span["attributes"].update(attrs)

    def add_event(self, span_key: str, name: str, attrs: Dict[str, Any] | None = None) -> None:
        span = self.store.get_open(span_key)
        if span is None:
            return
        a = self.redactor.attrs(attrs or {}) if self.redactor else (attrs or {})
        span["events"].append({"name": name, "ts_ns": _now_ns(), "attributes": a})

    def set_status(self, span_key: str, status: str, message: str = "") -> None:
        span = self.store.get_open(span_key)
        if span is None:
            return
        span["status"] = status
        if message:
            span["status_message"] = message

    def close(self, span_key: str, status: Optional[str] = None, message: str = "",
              pop_context: bool = False, end_ns: Optional[int] = None) -> Optional[Dict[str, Any]]:
        span = self.store.get_open(span_key)
        if span is None:
            return None
        if status:
            span["status"] = status
        if message:
            span["status_message"] = message
        if span["status"] == "UNSET":
            span["status"] = "OK"
        span["end_ns"] = end_ns or _now_ns()
        if pop_context:
            self.store.pop_context(span_key)
        closed = self.store.close_span(span_key)
        if closed:
            self.exporter.export([closed])
        return closed

    def flush_open(self) -> None:
        """On session end, close anything still open (defensive)."""
        for span in self.store.all_open():
            span["end_ns"] = _now_ns()
            if span["status"] == "UNSET":
                span["status"] = "OK"
            self.exporter.export([span])
        self.store.data["open"] = {}
