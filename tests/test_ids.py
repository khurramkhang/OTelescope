from otelescope.tracing import ids

def test_ids_deterministic_and_valid():
    t1 = ids.trace_id("sess-A"); t2 = ids.trace_id("sess-A")
    assert t1 == t2 and 0 < t1 < 2**128
    assert ids.trace_id("sess-A") != ids.trace_id("sess-B")
    s1 = ids.span_id("sess-A", "tool:t1")
    assert s1 == ids.span_id("sess-A", "tool:t1")
    assert s1 != ids.span_id("sess-A", "tool:t2")
    assert len(ids.hex_trace(t1)) == 32 and len(ids.hex_span(s1)) == 16
