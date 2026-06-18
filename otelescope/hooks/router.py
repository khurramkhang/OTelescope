"""Route a single hook event to span/cost/error side effects.

State that must persist across hook processes lives in the SpanStore meta
(recent tool calls for retry detection, seen paths for hallucination checks,
turn counter, subagent start timestamps, health counters).
"""
from __future__ import annotations
import time
from typing import Any, Dict

from ..config import Config
from ..tracing.span_store import SpanStore
from ..tracing.spans import SpanService
from ..tracing.exporter import build_exporter
from ..redaction import Redactor
from ..metrics import MetricsRecorder
from ..logging import StructuredLogger
from ..cost import transcript as tx
from ..cost.pricing import Pricing
from ..cost import attribution as attr
from ..errors import detectors as det
from ..errors.health import HealthInputs, health_score


class Router:
    def __init__(self, config: Config, payload: Dict[str, Any]):
        self.cfg = config
        self.payload = payload
        self.session_id = payload.get("session_id", "unknown-session")
        self.event = payload.get("hook_event_name", "")
        self.store = SpanStore(config.state_dir, self.session_id)
        self.store.load()
        self.log = StructuredLogger(config.state_dir, self.session_id)
        self.metrics = MetricsRecorder(config.state_dir, self.session_id)
        redactor = Redactor(config.redaction.enabled, config.redaction.rules)
        exporter = build_exporter(config, self.session_id)
        self.spans = SpanService(self.session_id, self.store, exporter, redactor)
        self.pricing = Pricing.load(config.cost.pricing_file, config.cost.unknown_model_fallback)
        m = self.store.meta()
        m.setdefault("turn", 0)
        m.setdefault("recent_tools", [])
        m.setdefault("seen_paths", [])
        m.setdefault("health", HealthInputs().__dict__.copy())

    # --- dispatch ------------------------------------------------------
    def handle(self) -> None:
        fn = getattr(self, f"on_{self.event}", None)
        if fn is None:
            self.log.info("ignored event", event=self.event)
        else:
            fn()
        self.store.save()

    # --- session -------------------------------------------------------
    def on_SessionStart(self) -> None:
        self.spans.open("agent.session", "session",
                        {"otelescope.agent.name": self.cfg.service_name,
                         "otelescope.agent.id": self.session_id,
                         "otelescope.cwd": self.payload.get("cwd", "")},
                        make_current=True)
        self.log.info("session started", trace_id=self.spans.__dict__.get("trace_id"))

    def on_SessionEnd(self) -> None:
        self._reconcile_and_finalize(reason=self.payload.get("reason", "other"))

    # --- turns ---------------------------------------------------------
    def on_UserPromptSubmit(self) -> None:
        m = self.store.meta()
        m["turn"] += 1
        key = f"turn:{m['turn']}"
        self.spans.open("agent.turn", key,
                        {"otelescope.turn.index": m["turn"]},
                        parent_key="session", make_current=True)

    def on_Stop(self) -> None:
        m = self.store.meta()
        key = f"turn:{m['turn']}"
        rows = tx.load_rows(self.payload.get("transcript_path", ""))
        cost = attr.session_cost(rows, self.pricing)
        self.spans.add_attrs(key, cost.as_attrs())
        self.spans.close(key, pop_context=True)
        self.metrics.record("otelescope.cost.turn", cost.usd, "counter", turn=str(m["turn"]))
        h = self.store.meta()["health"]
        h["successful_turns"] = h.get("successful_turns", 0) + 1

    # --- tools ---------------------------------------------------------
    def on_PreToolUse(self) -> None:
        tool = self.payload.get("tool_name", "tool")
        tuid = self.payload.get("tool_use_id", f"{tool}-{time.time_ns()}")
        key = f"tool:{tuid}"
        ti = self.payload.get("tool_input")
        self.spans.open(f"tool.{tool}", key,
                        {"gen_ai.tool.name": tool,
                         "otelescope.tool.use_id": tuid,
                         "otelescope.tool.input_keys": list(ti.keys()) if isinstance(ti, dict) else []})
        m = self.store.meta()
        now = time.time()
        # retry detection
        finding = det.detect_retry(tool, ti, m["recent_tools"], now,
                                   self.cfg.thresholds.retry_window_seconds)
        if finding:
            self.spans.add_event(key, "retry", finding.attributes)
            self.spans.add_attrs(key, {"otelescope.retry.count":
                                       (finding.attributes or {}).get("otelescope.retry.count", 1)})
            m["health"]["retries"] = m["health"].get("retries", 0) + 1
            self.metrics.record("otelescope.errors", 1, "counter", error_kind="retry")
        m["recent_tools"].append({"tool_name": tool,
                                  "input_sig": det.normalize_input(ti), "ts": now})
        m["recent_tools"] = m["recent_tools"][-50:]
        # opt-in hallucination heuristic: check BEFORE recording this path as seen
        if self.cfg.detect_hallucinations:
            hf = det.detect_hallucination(tool, ti, set(m["seen_paths"]))
            if hf:
                self.spans.add_event(key, "suspect_hallucination", hf.attributes)
                self.spans.add_attrs(key, {"otelescope.suspect.hallucination": True,
                                           "otelescope.suspect.confidence": hf.confidence})
                self.metrics.record("otelescope.suspect", 1, "counter", signal="hallucination")
        # remember discovered paths (proxy for paths the agent has surfaced)
        if isinstance(ti, dict):
            for k in ("file_path", "path", "pattern"):
                if ti.get(k):
                    m["seen_paths"].append(ti[k])
        m["seen_paths"] = m["seen_paths"][-200:]

    def on_PostToolUse(self) -> None:
        self._close_tool(failure=False)

    def on_PostToolUseFailure(self) -> None:
        self._close_tool(failure=True)

    def _close_tool(self, failure: bool) -> None:
        tool = self.payload.get("tool_name", "tool")
        tuid = self.payload.get("tool_use_id", "")
        key = f"tool:{tuid}"
        span = self.store.get_open(key)
        m = self.store.meta()
        m["health"]["tool_calls"] = m["health"].get("tool_calls", 0) + 1
        resp = self.payload.get("tool_response")
        status, msg = "OK", ""
        finding = det.detect_tool_failure(self.event, resp)
        if failure and finding is None:
            finding = det.Finding("tool_failure", "PostToolUseFailure", 1.0)
        if finding:
            status, msg = "ERROR", finding.message
            self.spans.add_attrs(key, {det.ERROR_KIND: finding.kind})
            self.spans.add_event(key, "exception", {"kind": finding.kind, "message": finding.message})
            m["health"]["errors"] = m["health"].get("errors", 0) + 1
            self.metrics.record("otelescope.errors", 1, "counter", error_kind=finding.kind)
        if span:
            dur = (time.time_ns() - span["start_ns"]) / 1e9
            thr = self.cfg.thresholds.tool_timeout_seconds.get(
                tool, self.cfg.thresholds.tool_timeout_seconds.get("default", 60))
            to = det.detect_timeout(dur, thr)
            if to:
                self.spans.add_event(key, "timeout", to.attributes)
                self.spans.add_attrs(key, {det.ERROR_KIND: "timeout"})
                m["health"]["timeouts"] = m["health"].get("timeouts", 0) + 1
                self.metrics.record("otelescope.errors", 1, "counter", error_kind="timeout")
            self.metrics.record("otelescope.tool.duration_ms", round(dur * 1000, 2), "histogram", tool=tool)
        self.spans.close(key, status=status, message=msg)

    # --- subagents -----------------------------------------------------
    def on_SubagentStart(self) -> None:
        atype = self.payload.get("agent_type", "subagent")
        start_ns = time.time_ns()
        key = f"subagent:{atype}:{start_ns}"
        m = self.store.meta()
        m.setdefault("subagents", {})[atype] = {"key": key, "start_ts": time.time(), "start_ns": start_ns}
        self.spans.open(f"subagent.{atype}", key,
                        {"gen_ai.agent.name": atype,
                         "otelescope.subagent.type": atype,
                         "otelescope.subagent.id": key},
                        make_current=True, start_ns=start_ns)

    def on_SubagentStop(self) -> None:
        atype = self.payload.get("agent_type", "subagent")
        m = self.store.meta()
        info = m.get("subagents", {}).get(atype)
        if not info:
            return
        key = info["key"]
        rows = tx.load_rows(self.payload.get("transcript_path", ""))
        cost, strategy = attr.subagent_cost(rows, self.pricing, info["start_ts"], time.time())
        self.spans.add_attrs(key, {**cost.as_attrs(), "otelescope.cost.strategy": strategy})
        self.spans.close(key, pop_context=True)
        self.metrics.record("otelescope.cost.subagent", cost.usd, "histogram", subagent=atype)

    # --- notifications -------------------------------------------------
    def on_Notification(self) -> None:
        parent = self.store.current_parent_key() or "session"
        self.spans.add_event(parent, "notification", {"message": self.payload.get("message", "")})

    # --- finalize ------------------------------------------------------
    def _reconcile_and_finalize(self, reason: str) -> None:
        rows = tx.load_rows(self.payload.get("transcript_path", ""))
        cost = attr.session_cost(rows, self.pricing)
        self.spans.add_attrs("session", {**cost.as_attrs(), "otelescope.session.end_reason": reason})
        h = HealthInputs(**{k: self.store.meta()["health"].get(k, 0) for k in HealthInputs().__dict__})
        h.session_usd = cost.usd
        score = health_score(h)
        self.spans.add_attrs("session", {"otelescope.health.score": score})
        self.metrics.record("otelescope.cost.session", cost.usd, "counter")
        self.metrics.record("otelescope.health.score", score, "gauge")
        self.spans.close("session", pop_context=True)
        self.spans.flush_open()
        self.log.info("session finalized", reason=reason, usd=cost.usd, health=score)
