# Observing Claude Code agents with OpenTelemetry: cost, failures, and trace trees

*How I built Otelescope, a fail-open observability layer that turns Claude Code's hook
lifecycle into OTel traces, metrics, and structured logs — with per-subagent cost attribution
and heuristic failure detection.*

## The problem

A Claude Code session looks simple from the outside: you ask, it works, you get an answer.
Underneath, it's a tree: the main agent reasons, calls tools, sometimes spawns **subagents**
that have their own tool calls, occasionally retries, and bills tokens against several models
at different prices. When something goes wrong — a run costs 5× what you expected, a subagent
silently failed, an edit touched a file that was never read — you have almost no visibility.

I wanted three things: a **trace tree** of every session, **cost attributed to the right node**
(especially subagents), and **automatic failure detection** — all exported to tools I already
run. OpenTelemetry is the obvious target: if I can shape agent execution into spans, every
existing tracing backend works for free.

## Why AI observability is different

Classic APM assumes synchronous request/response services and in-process context propagation.
Agents break both assumptions:

- Execution is a **tree of LLM turns and tool calls**, not a linear request.
- **Multi-agent**: subagents nest under a parent and need their own cost/error rollups.
- **Non-determinism**: retries, partial failures, and "looks-right-but-wrong" outputs.
- The interesting cost metric isn't latency — it's **dollars per workflow**.

## Claude Code hooks, briefly

Claude Code exposes lifecycle **hooks** — `SessionStart`, `UserPromptSubmit`, `PreToolUse`,
`PostToolUse`, `PostToolUseFailure`, `SubagentStart`, `SubagentStop`, `Stop`, `SessionEnd`, and
more. You register a shell command per event; Claude Code runs it as a **separate process** and
streams a JSON payload on stdin:

```json
{
  "session_id": "abc123",
  "transcript_path": "/Users/.../<id>.jsonl",
  "cwd": "/Users/me/project",
  "hook_event_name": "PreToolUse",
  "tool_name": "Bash",
  "tool_use_id": "t2",
  "tool_input": { "command": "pytest -q" }
}
```

Two facts shaped the whole design:

1. Hooks are **short-lived, independent processes** — there is no long-lived object to hang a
   span on across `PreToolUse` → `PostToolUse`.
2. The payloads **don't include token counts**. Usage lives in the **transcript JSONL** at
   `transcript_path`, one `usage` block per assistant message (with `model` and, for subagent
   work, an `isSidechain` flag).

## OTel integration design

### Architecture

```mermaid
flowchart TB
    subgraph CC[Claude Code]
      H[hook events] --> ENT["otelescope hook < event >"]
      T[transcript.jsonl] --> CE
    end
    ENT --> SW{enabled?}
    SW -- no --> NOOP[exit 0]
    SW -- yes --> CORE
    subgraph CORE[Otelescope core]
      SM[span manager + store] --> EXP
      CE[cost reconciler] --> EXP
      ED[error detectors] --> EXP
      RED[PII redactor] --> EXP
    end
    EXP[OTLP exporter] --> BK[any OTLP backend]
```

### Correlating spans across processes

Since I can't use in-process context, every id is **derived deterministically** from stable
keys, so the same logical entity maps to the same id on every hook invocation:

```python
trace_id = hash("otelescope/trace/" + session_id)              # 128-bit
span_id  = hash("otelescope/span/" + session_id + "/" + key)   # 64-bit
# key examples: "session", "turn:3", "tool:<tool_use_id>", "subagent:<type>:<start_ns>"
```

A tiny **span store** (JSON under `~/.otelescope/sessions/<id>/`) persists open spans and a
parent-context stack between processes. `PreToolUse` opens a span keyed by `tool_use_id`;
`PostToolUse` reloads, closes it, and exports. A file lock guards concurrent hooks.

### The span tree

```mermaid
flowchart TD
  S[agent.session] --> P[agent.turn]
  P --> R[tool.Read]
  P --> B[tool.Bash]
  P --> SA[subagent.Explore]
  SA --> G[tool.Grep]
  SA --> R2[tool.Read]
  B --> E[event: exception]
```

Spans are built into real OpenTelemetry `ReadableSpan` objects with the deterministic
`SpanContext`, then handed to the OTLP exporter — so parent/child links and trace ids survive
across processes and render correctly in Jaeger or Tempo.

## Cost visibility for subagents

The cost engine is a **transcript reconciler**, not a hook-field reader:

```mermaid
flowchart LR
  TR[transcript.jsonl] --> RC[parse usage rows]
  RC --> PR[pricing table $/Mtok]
  PR --> A1[session cost]
  PR --> A2[turn cost]
  PR --> A3[subagent cost]
```

Per-subagent cost is the tricky part. Subagent LLM turns appear as **sidechain** rows in the
transcript. On `SubagentStop` I sum the sidechain rows inside the subagent's execution window
(strategy `sidechain`); if a transcript version doesn't mark them clearly, I fall back to
**time-boxing** every usage row in `[start, end]` (strategy `timebox`). Each span records which
strategy was used, so the number is never silently wrong:

```python
side = [r for r in rows if r.is_sidechain and in_window(r)]
return (sum_cost(side), "sidechain") if side else (sum_cost(window(rows)), "timebox")
```

Pricing is a versioned `pricing.yaml` keyed by model with input/output/cache rates. Unknown
models fall back to a default and set `otelescope.cost.estimated=true` so dashboards can tell
exact from estimated.

## Detecting failures and bugs

All detectors are pure functions over payload fragments, so they're easy to test:

- **Tool failure** — `PostToolUseFailure`, non-zero exit, `is_error`, or stderr markers.
- **Timeout** — span duration over a per-tool threshold (`Bash` gets more headroom).
- **Retry** — identical normalized `tool_input` for the same tool within a window → `retry.count`.
- **Invalid output** — optional per-tool regex validators.
- **Hallucination (opt-in)** — an `Edit`/`Write` to a path **no prior `Glob`/`Grep`/`Read`
  surfaced**. Flag + confidence only, never blocking. Reads are excluded — reading a new path
  is how an agent legitimately discovers files.

These feed an **Agent Health Score** (0–100), a weighted blend of error/retry/timeout rates and
cost-per-successful-turn, emitted as a session gauge.

## Demo walkthrough

`python demo/simulate_session.py` drives a synthetic session through the real pipeline:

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

You can see the failed Bash, the detected retry of the same command, the subagent's precise
sidechain cost, and the ungrounded edit — all as a single trace.

## Best practices I baked in

OTel GenAI semantic conventions (`gen_ai.*`) plus a clean `otelescope.*` namespace;
structured JSON logs carrying `trace_id`/`span_id`; `parent_based_traceid_ratio` sampling with
guidance to tail-sample errors/expensive sessions at the collector; PII redaction before
export; OTLP-over-TLS with header-based auth; retries as span events (not duplicate spans);
custom metrics alongside traces; and dashboard/alert recommendations (cost-spike, failure-rate,
health-score).

## Lessons learned

- **Stateless hooks force you to externalize state.** Deterministic ids + a small span store
  beat trying to keep OTel context alive.
- **Cost isn't in the hook — it's in the transcript.** Treating the transcript as the source of
  truth, and recording the attribution *strategy*, kept the numbers honest.
- **Observability must be fail-open.** Every error is caught and the hook still exits 0.
- **Heuristics should flag, not block.** Especially hallucination signals — ship them off by
  default and make confidence explicit.

## Future enhancements

Real-time cost dashboard, session replay from stored traces, subagent performance ranking,
cost-anomaly detection, a trace-based debugging workflow, and a one-command docker-compose
stack (Collector + Jaeger + Prometheus + Grafana).
