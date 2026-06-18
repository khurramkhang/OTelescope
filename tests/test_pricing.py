from otelescope.cost.pricing import Pricing

def test_known_model_cost():
    p = Pricing.load()
    usd, est = p.cost_usd("claude-opus-4-8",
                          {"input_tokens": 1_000_000, "output_tokens": 0})
    assert round(usd, 2) == 15.00 and est is False

def test_unknown_model_estimated():
    p = Pricing.load(fallback="estimate")
    usd, est = p.cost_usd("mystery-model",
                          {"input_tokens": 1_000_000, "output_tokens": 0})
    assert est is True and usd > 0
