from otelescope.redaction import Redactor

def test_redacts_secrets_and_emails():
    r = Redactor(True)
    out = r.value("contact a@b.com key=sk-ABCDEFGHIJKLMNOP1234")
    assert "a@b.com" not in out and "sk-ABCDEF" not in out
    assert r.attrs({"x": "ok"})["x"] == "ok"

def test_disabled_passthrough():
    r = Redactor(False)
    assert r.value("a@b.com") == "a@b.com"
