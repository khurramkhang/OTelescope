import json
from pathlib import Path
from otelescope.cost import transcript as tx
from otelescope.cost.pricing import Pricing
from otelescope.cost import attribution as attr

def _write(tmp_path):
    rows = [
        {"timestamp": 100.0, "isSidechain": False,
         "message": {"model": "claude-opus-4-8",
                     "usage": {"input_tokens": 100, "output_tokens": 50}}},
        {"timestamp": 101.0, "isSidechain": True,
         "message": {"model": "claude-sonnet-4-6",
                     "usage": {"input_tokens": 200, "output_tokens": 80}}},
    ]
    f = tmp_path / "t.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in rows))
    return str(f)

def test_session_and_subagent_cost(tmp_path):
    f = _write(tmp_path)
    rows = tx.load_rows(f)
    assert len(rows) == 2
    p = Pricing.load()
    sess = attr.session_cost(rows, p)
    assert sess.input_tokens == 300 and sess.usd > 0
    sub, strategy = attr.subagent_cost(rows, p, 100.5, 101.5)
    assert strategy == "sidechain" and sub.input_tokens == 200
