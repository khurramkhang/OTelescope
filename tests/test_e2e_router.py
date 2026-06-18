import json
from pathlib import Path
from otelescope.config import Config
from otelescope.hooks.router import Router

def _cfg(tmp_path):
    return Config(backend_profile="file", state_dir=str(tmp_path / "state"),
                  detect_hallucinations=True)

def _transcript(tmp_path):
    f = tmp_path / "t.jsonl"
    f.write_text(json.dumps({"timestamp": 1.0, "isSidechain": False,
                 "message": {"model": "claude-opus-4-8",
                 "usage": {"input_tokens": 100, "output_tokens": 50}}}))
    return str(f)

def test_full_session_produces_tree(tmp_path):
    cfg = _cfg(tmp_path)
    tp = _transcript(tmp_path)
    sid = "s1"
    base = {"session_id": sid, "transcript_path": tp, "cwd": str(tmp_path)}
    def fire(ev, **e): Router(cfg, {**base, "hook_event_name": ev, **e}).handle()
    fire("SessionStart")
    fire("UserPromptSubmit")
    fire("PreToolUse", tool_name="Read", tool_use_id="t1", tool_input={"file_path": "/a"})
    fire("PostToolUse", tool_name="Read", tool_use_id="t1", tool_response={"returncode": 0})
    fire("PreToolUse", tool_name="Bash", tool_use_id="t2", tool_input={"command": "x"})
    fire("PostToolUseFailure", tool_name="Bash", tool_use_id="t2",
         tool_response={"returncode": 1, "is_error": True})
    fire("Stop")
    fire("SessionEnd", reason="clear")

    spans_file = Path(cfg.state_dir) / "sessions" / sid / "spans.jsonl"
    spans = [json.loads(l) for l in spans_file.read_text().splitlines() if l.strip()]
    names = {s["name"] for s in spans}
    assert "agent.session" in names and "agent.turn" in names
    assert any(s["name"] == "tool.Bash" and s["status"] == "ERROR" for s in spans)
    session = next(s for s in spans if s["name"] == "agent.session")
    assert "otelescope.health.score" in session["attributes"]
    # parent/child correctness: tool spans nest under the turn
    by_id = {s["span_id"]: s for s in spans}
    tool = next(s for s in spans if s["name"] == "tool.Read")
    assert by_id[tool["parent_span_id"]]["name"] == "agent.turn"
