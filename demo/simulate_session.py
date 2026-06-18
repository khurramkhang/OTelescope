#!/usr/bin/env python3
"""Otelescope demo: simulate a full Claude Code session end-to-end.

No live Claude Code needed. This script:
  1. writes a realistic transcript.jsonl (main-agent + a subagent sidechain),
  2. feeds a sequence of hook payloads through the real Router pipeline,
  3. prints the resulting span tree, per-subagent cost, errors, and health.

Run:  python demo/simulate_session.py
"""
from __future__ import annotations
import json
import sys
import time
import tempfile
from pathlib import Path

# allow running from the repo root without install
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from otelescope.config import Config
from otelescope.hooks.router import Router

SESSION = "demo-session-0001"


def _iso(ts: float) -> str:
    import datetime
    return datetime.datetime.utcfromtimestamp(ts).isoformat() + "Z"


def append_usage(path: Path, model: str, usage: dict, is_sidechain: bool = False) -> None:
    """Append one assistant-message usage row with a REAL wall-clock timestamp.

    Mirrors how Claude Code grows transcript.jsonl during a live session, so the
    subagent's sidechain rows fall inside its real execution window and the
    precise 'sidechain' cost-attribution strategy is exercised.
    """
    row = {"timestamp": _iso(time.time()), "isSidechain": is_sidechain,
           "message": {"model": model, "usage": usage}}
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def fire(cfg: Config, payload: dict) -> None:
    Router(cfg, payload).handle()


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="otelescope-demo-"))
    state = work / "state"
    transcript = work / "transcript.jsonl"
    transcript.write_text("")  # grows over the "session"

    cfg = Config(
        enabled=True,
        service_name="demo-claude-project",
        backend_profile="file",          # spans -> state/sessions/<id>/spans.jsonl
        detect_hallucinations=True,       # opt-in, ON for the demo
        state_dir=str(state),
    )

    base = {"session_id": SESSION, "transcript_path": str(transcript), "cwd": str(work)}

    def p(event, **extra):
        return {**base, "hook_event_name": event, **extra}

    # ---- the simulated session ----
    fire(cfg, p("SessionStart"))
    fire(cfg, p("UserPromptSubmit", prompt="Refactor the auth module and run tests"))
    # main agent thinks (opus)
    append_usage(transcript, "claude-opus-4-8",
                 {"input_tokens": 1200, "output_tokens": 300,
                  "cache_read_input_tokens": 800, "cache_creation_input_tokens": 0})

    # a normal Read
    fire(cfg, p("PreToolUse", tool_name="Read", tool_use_id="t1",
                tool_input={"file_path": "/home/user/app/auth.py"}))
    time.sleep(0.02)
    fire(cfg, p("PostToolUse", tool_name="Read", tool_use_id="t1",
                tool_response={"content": "def login(): ...", "returncode": 0}))

    # a Bash that FAILS
    fire(cfg, p("PreToolUse", tool_name="Bash", tool_use_id="t2",
                tool_input={"command": "pytest -q"}))
    time.sleep(0.02)
    fire(cfg, p("PostToolUseFailure", tool_name="Bash", tool_use_id="t2",
                tool_response={"stderr": "Traceback (most recent call last): AssertionError",
                               "returncode": 1, "is_error": True}))

    # a RETRY of the same Bash command
    fire(cfg, p("PreToolUse", tool_name="Bash", tool_use_id="t3",
                tool_input={"command": "pytest -q"}))
    time.sleep(0.02)
    fire(cfg, p("PostToolUse", tool_name="Bash", tool_use_id="t3",
                tool_response={"stdout": "1 passed", "returncode": 0}))

    # a subagent run (Explore) with two nested tool calls — its LLM turns are
    # recorded as sidechain rows during this window (sonnet)
    fire(cfg, p("SubagentStart", agent_type="Explore"))
    append_usage(transcript, "claude-sonnet-4-6",
                 {"input_tokens": 5000, "output_tokens": 1500,
                  "cache_read_input_tokens": 0, "cache_creation_input_tokens": 2000},
                 is_sidechain=True)
    fire(cfg, p("PreToolUse", tool_name="Grep", tool_use_id="t4",
                tool_input={"pattern": "login", "path": "/home/user/app"}))
    time.sleep(0.02)
    fire(cfg, p("PostToolUse", tool_name="Grep", tool_use_id="t4",
                tool_response={"matches": 3, "returncode": 0}))
    # Read of a path Grep DID surface (not a hallucination)
    fire(cfg, p("PreToolUse", tool_name="Read", tool_use_id="t5",
                tool_input={"file_path": "/home/user/app"}))
    time.sleep(0.02)
    fire(cfg, p("PostToolUse", tool_name="Read", tool_use_id="t5",
                tool_response={"content": "...", "returncode": 0}))
    append_usage(transcript, "claude-sonnet-4-6",
                 {"input_tokens": 3000, "output_tokens": 900,
                  "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 0},
                 is_sidechain=True)
    fire(cfg, p("SubagentStop", agent_type="Explore"))
    # main agent resumes (opus)
    append_usage(transcript, "claude-opus-4-8",
                 {"input_tokens": 2000, "output_tokens": 700,
                  "cache_read_input_tokens": 1500, "cache_creation_input_tokens": 0})

    # an Edit referencing an UNSEEN path -> opt-in hallucination flag
    fire(cfg, p("PreToolUse", tool_name="Edit", tool_use_id="t6",
                tool_input={"file_path": "/home/user/app/ghost_module.py"}))
    time.sleep(0.02)
    fire(cfg, p("PostToolUse", tool_name="Edit", tool_use_id="t6",
                tool_response={"ok": True, "returncode": 0}))

    fire(cfg, p("Stop"))
    fire(cfg, p("SessionEnd", reason="clear"))

    # ---- report ----
    spans_file = state / "sessions" / SESSION / "spans.jsonl"
    metrics_file = state / "sessions" / SESSION / "metrics.jsonl"
    spans = [json.loads(l) for l in spans_file.read_text().splitlines() if l.strip()]
    metrics = [json.loads(l) for l in metrics_file.read_text().splitlines() if l.strip()]

    print_report(spans, metrics, work)
    return 0


def print_report(spans, metrics, work):
    by_id = {s["span_id"]: s for s in spans}
    children = {}
    for s in spans:
        children.setdefault(s.get("parent_span_id"), []).append(s)

    print("\n" + "=" * 70)
    print("OTELESCOPE DEMO — reconstructed trace")
    print("=" * 70)

    def walk(parent_id, depth=0):
        for s in sorted(children.get(parent_id, []), key=lambda x: x["start_unix_nano"]):
            a = s["attributes"]
            usd = a.get("otelescope.cost.usd")
            cost = f"  ${usd:.5f}" if usd else ""
            status = s["status"]
            badge = {"OK": "ok", "ERROR": "ERR"}.get(status, status)
            extras = []
            if a.get("otelescope.error.kind"): extras.append("kind=" + a["otelescope.error.kind"])
            if a.get("otelescope.retry.count"): extras.append("retry")
            if a.get("otelescope.suspect.hallucination"): extras.append("HALLUCINATION?")
            if a.get("otelescope.cost.strategy"): extras.append("cost=" + a["otelescope.cost.strategy"])
            dur = f' {s["duration_ms"]}ms' if s.get("duration_ms") else ""
            print(f'{"  " * depth}- {s["name"]:<22} [{badge}]{dur}{cost}  {" ".join(extras)}')
            walk(s["span_id"], depth + 1)

    walk(None)

    print("\n" + "-" * 70)
    print("METRICS")
    print("-" * 70)
    for m in metrics:
        lbl = " ".join(f"{k}={v}" for k, v in m.get("labels", {}).items())
        print(f'  {m["name"]:<30} {m["value"]:<12} {m["kind"]:<10} {lbl}')

    session = next((s for s in spans if s["name"] == "agent.session"), None)
    if session:
        a = session["attributes"]
        print("\n" + "-" * 70)
        print("SESSION SUMMARY")
        print("-" * 70)
        print(f'  total cost   : ${a.get("otelescope.cost.usd", 0):.5f}')
        print(f'  input tokens : {a.get("gen_ai.usage.input_tokens", 0)}')
        print(f'  output tokens: {a.get("gen_ai.usage.output_tokens", 0)}')
        print(f'  health score : {a.get("otelescope.health.score", "n/a")}/100')
        print(f'  end reason   : {a.get("otelescope.session.end_reason", "")}')
    print(f"\n(raw spans + metrics under: {work})\n")


if __name__ == "__main__":
    raise SystemExit(main())
