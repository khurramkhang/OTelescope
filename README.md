# Otelescope 🔭

**AI observability for Claude Code, built on OpenTelemetry.**

Otelescope turns Claude Code's hook lifecycle into OpenTelemetry **traces**, **metrics**,
and **structured logs** — so you get a full trace tree of every session, per-subagent
**cost attribution**, and automatic **failure / retry / timeout / hallucination** detection,
exportable to any OTLP backend (Jaeger, Tempo, Grafana, Datadog, Honeycomb, …).

It installs as a Python package with a CLI, has a **master on/off switch**, and is **fail-open**:
observability can never slow down or break your agent.

```
agent.session                      $0.194   health 85.6/100
└─ agent.turn                      $0.194
   ├─ tool.Read            [ok]
   ├─ tool.Bash            [ERR]   kind=tool_failure
   ├─ tool.Bash            [ok]    retry
   ├─ subagent.Explore     [ok]    $0.068   cost=sidechain
   │  ├─ tool.Grep         [ok]
   │  └─ tool.Read         [ok]
   └─ tool.Edit            [ok]    HALLUCINATION?
```

---

## Why

Claude Code is a multi-step, multi-agent system. You see the final answer, but not which
tools ran, how long they took, what a subagent cost, or where it silently retried or produced
an ungrounded edit. Traditional APM assumes synchronous services; agents are **trees of LLM
turns and tool calls**. Otelescope maps that tree onto OTel's parent/child span model so your
existing tracing backend "just works."

## How it works (the one important idea)

Claude Code hooks fire as **separate short-lived processes** and their payloads carry
`session_id`, `transcript_path`, `cwd`, `tool_name`, `tool_response`, … **but not token counts.**
Token usage lives in the **transcript JSONL** at `transcript_path`. So Otelescope:

1. **Correlates spans across processes** using *deterministic* trace/span IDs derived from
   stable keys (`session_id`, `tool_use_id`, …) plus a persisted parent-context stack — no
   in-process OTel context needed.
2. **Reconciles cost from the transcript**, attributing tokens to the right span: per session,
   per turn, and **per subagent** (using sidechain rows when available, otherwise a time-boxed
   fallback).

## Install

```bash
pip install otelescope            # core (console/file exporters, zero heavy deps)
pip install "otelescope[otlp]"    # + real OpenTelemetry OTLP/gRPC exporter
```

## Quick start

```bash
# 1. write config + print the hook block for Claude Code
otelescope init --backend console

# 2. (optional) auto-merge hooks into a settings.json
otelescope init --backend otlp-generic --claude-settings ~/.claude/settings.json

# 3. check wiring
otelescope status
otelescope doctor
```

`init` wires every lifecycle event to `otelescope hook <Event>`. Claude Code then streams hook
payloads to Otelescope on stdin during your sessions.

## Try the demo (no Claude Code needed)

```bash
python demo/simulate_session.py
```

It synthesizes a realistic session (a failed Bash, a retry, a nested `Explore` subagent with a
sidechain, and an ungrounded `Edit`), runs it through the **real pipeline**, and prints the
reconstructed trace, metrics, per-subagent cost, and health score.

## Backend profiles (switchable)

Set `backend_profile` in config or `OTELESCOPE_BACKEND`:

| profile | what it does |
|---|---|
| `console` | pretty JSON spans to stdout (no deps) — great for local dev |
| `file` | append OTLP-shaped JSON spans to `<state_dir>/sessions/<id>/spans.jsonl` |
| `otlp-generic` | real OpenTelemetry `ReadableSpan` → OTLP/gRPC to any collector |
| `jaeger` / `grafana-tempo` | aliases of `otlp-generic` (both ingest OTLP) |

If the OTel SDK isn't installed, `otlp-*` profiles **degrade gracefully** to `file`.

## The switch

```bash
export OTELESCOPE_ENABLED=0      # instant, total no-op — zero overhead, nothing written
```

Enforced in three places: `init` only wires hooks if you opt in, the hook entrypoint
short-circuits, and the exporter becomes a no-op.

## Span attributes (OTel GenAI semantic conventions + otelescope.*)

`gen_ai.tool.name`, `gen_ai.agent.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`,
`gen_ai.usage.output_tokens`, plus `otelescope.cost.usd`, `otelescope.cost.strategy`,
`otelescope.retry.count`, `otelescope.error.kind`, `otelescope.suspect.hallucination`,
`otelescope.health.score`, and correlation ids `otelescope.session.id` / `otelescope.trace.id`.

## What it detects

Tool failures (`PostToolUseFailure`, non-zero exit, error markers), timeouts (per-tool
thresholds), retries (identical tool input within a window), invalid output (optional
per-tool regex validators), and — **opt-in only** — ungrounded edits as a hallucination
heuristic (flag + confidence, never blocking).

## Security & privacy

PII/secret **redaction** runs on span attributes before export (API keys, emails, absolute
paths, env values — configurable). Use OTLP over TLS and pass vendor auth via
`exporter.headers`. Otelescope never logs secrets and is fail-open.

## Configuration

See `config.example.yaml`. Resolution order: packaged defaults → `~/.otelescope/config.yaml`
→ `./.otelescope.yaml` → environment variables.

## Project layout

```
otelescope/        config · switch · logging · redaction · metrics · cli
  tracing/         ids · span_store · spans · exporter (backend profiles)
  cost/            transcript · pricing · attribution
  errors/          detectors · health
  hooks/           entrypoint (stdin, fail-open) · router
  data/pricing.yaml
demo/              simulate_session.py
tests/             unit + e2e
docs/blog/         technical write-up
```

## Tests

```bash
pip install "otelescope[dev]" && pytest -q
```

## Roadmap

Real-time cost dashboard, session replay from traces, subagent performance ranking, cost
anomaly detection, and a one-command docker-compose stack (Collector + Jaeger + Prometheus +
Grafana). See `docs/blog/` for the design narrative.

## License

MIT.
