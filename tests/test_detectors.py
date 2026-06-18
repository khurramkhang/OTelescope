from otelescope.errors import detectors as det

def test_tool_failure_detection():
    assert det.detect_tool_failure("PostToolUseFailure", None).kind == "tool_failure"
    assert det.detect_tool_failure("PostToolUse", {"returncode": 1}).kind == "tool_failure"
    assert det.detect_tool_failure("PostToolUse", {"returncode": 0}) is None

def test_timeout_and_retry():
    assert det.detect_timeout(120, 60).kind == "timeout"
    assert det.detect_timeout(10, 60) is None
    recent = [{"tool_name": "Bash", "input_sig": det.normalize_input({"command": "x"}), "ts": 100}]
    f = det.detect_retry("Bash", {"command": "x"}, recent, 101, 120)
    assert f and f.kind == "retry"

def test_hallucination_optin():
    assert det.detect_hallucination("Read", {"file_path": "/seen"}, {"/seen"}) is None
    f = det.detect_hallucination("Edit", {"file_path": "/ghost"}, {"/seen"})
    assert f and f.kind == "suspect_hallucination"
