"""Exporter factory with switchable backend profiles.

Backends:
  console        -> pretty JSON spans to stdout (no deps)
  file           -> append OTLP-ish JSON spans to <state_dir>/spans.jsonl
  otlp-generic   -> real OpenTelemetry ReadableSpan -> OTLPSpanExporter (gRPC)
  jaeger         -> alias of otlp-generic (Jaeger 1.35+ ingests OTLP)
  grafana-tempo  -> alias of otlp-generic

If the OpenTelemetry SDK is not installed, otlp profiles degrade gracefully to
the file exporter so the framework still works (fail-open philosophy).

A "span dict" has: name, kind, span_key, span_id(int), parent_id(int|None),
trace_id(int), start_ns, end_ns, status ("OK"/"ERROR"/"UNSET"),
status_message, attributes(dict), events(list of {name, ts_ns, attributes}).
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict, List

try:
    from opentelemetry.sdk.trace import ReadableSpan, Event
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.util.instrumentation import InstrumentationScope
    from opentelemetry.trace import SpanContext, TraceFlags, SpanKind
    from opentelemetry.trace.status import Status, StatusCode
    _OTEL = True
except Exception:  # pragma: no cover
    _OTEL = False


class BaseExporter:
    def export(self, spans: List[Dict[str, Any]]) -> None: ...
    def shutdown(self) -> None: ...


class ConsoleExporter(BaseExporter):
    def export(self, spans: List[Dict[str, Any]]) -> None:
        for s in spans:
            print("[otelescope span] " + json.dumps(_to_wire(s), indent=2))


class FileExporter(BaseExporter):
    def __init__(self, state_dir: str, session_id: str):
        d = Path(state_dir) / "sessions" / session_id
        d.mkdir(parents=True, exist_ok=True)
        self.path = d / "spans.jsonl"

    def export(self, spans: List[Dict[str, Any]]) -> None:
        with open(self.path, "a", encoding="utf-8") as fh:
            for s in spans:
                fh.write(json.dumps(_to_wire(s)) + "\n")


class OTLPExporter(BaseExporter):
    def __init__(self, service_name: str, endpoint: str, headers: Dict[str, str], timeout: int):
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        self.resource = Resource.create({"service.name": service_name, "telemetry.sdk.name": "otelescope"})
        self.scope = InstrumentationScope("otelescope", "0.1.0")
        self._exp = OTLPSpanExporter(
            endpoint=endpoint,
            headers=tuple(headers.items()) if headers else None,
            timeout=timeout,
        )

    def export(self, spans: List[Dict[str, Any]]) -> None:
        readable = [_to_readable(s, self.resource, self.scope) for s in spans]
        self._exp.export(readable)

    def shutdown(self) -> None:
        try:
            self._exp.shutdown()
        except Exception:
            pass


def _to_wire(s: Dict[str, Any]) -> Dict[str, Any]:
    from .ids import hex_trace, hex_span
    return {
        "name": s["name"],
        "trace_id": hex_trace(s["trace_id"]),
        "span_id": hex_span(s["span_id"]),
        "parent_span_id": hex_span(s["parent_id"]) if s.get("parent_id") else None,
        "kind": s.get("kind", "INTERNAL"),
        "start_unix_nano": s["start_ns"],
        "end_unix_nano": s.get("end_ns"),
        "duration_ms": round((s["end_ns"] - s["start_ns"]) / 1e6, 3) if s.get("end_ns") else None,
        "status": s.get("status", "UNSET"),
        "status_message": s.get("status_message", ""),
        "attributes": s.get("attributes", {}),
        "events": s.get("events", []),
    }


def _to_readable(s: Dict[str, Any], resource, scope):  # pragma: no cover (needs OTel)
    ctx = SpanContext(s["trace_id"], s["span_id"], is_remote=False, trace_flags=TraceFlags(TraceFlags.SAMPLED))
    parent = None
    if s.get("parent_id"):
        parent = SpanContext(s["trace_id"], s["parent_id"], is_remote=False,
                             trace_flags=TraceFlags(TraceFlags.SAMPLED))
    code = {"OK": StatusCode.OK, "ERROR": StatusCode.ERROR}.get(s.get("status", "UNSET"), StatusCode.UNSET)
    events = [Event(e["name"], attributes=e.get("attributes", {}), timestamp=e.get("ts_ns"))
              for e in s.get("events", [])]
    return ReadableSpan(
        name=s["name"],
        context=ctx,
        parent=parent,
        resource=resource,
        attributes=s.get("attributes", {}),
        events=tuple(events),
        kind=SpanKind.INTERNAL,
        status=Status(code, s.get("status_message") or None),
        start_time=s["start_ns"],
        end_time=s.get("end_ns"),
        instrumentation_scope=scope,
    )


def build_exporter(config, session_id: str) -> BaseExporter:
    profile = config.backend_profile
    if profile == "console":
        return ConsoleExporter()
    if profile == "file":
        return FileExporter(config.state_dir, session_id)
    if profile in ("otlp-generic", "jaeger", "grafana-tempo"):
        if not _OTEL:
            return FileExporter(config.state_dir, session_id)  # graceful degrade
        return OTLPExporter(config.service_name, config.exporter.endpoint,
                            config.exporter.headers, config.exporter.timeout_seconds)
    return FileExporter(config.state_dir, session_id)
