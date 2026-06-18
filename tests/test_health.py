from otelescope.errors.health import HealthInputs, health_score

def test_health_ranges():
    assert health_score(HealthInputs(tool_calls=10, errors=0, successful_turns=2)) > 95
    bad = health_score(HealthInputs(tool_calls=10, errors=8, retries=5, timeouts=3,
                                    successful_turns=1, session_usd=5))
    assert 0 <= bad < 60
