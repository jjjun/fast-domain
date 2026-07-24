from fast_domain.redaction import redact_sensitive_text, sanitize_traceback


def test_redact_sensitive_text_masks_headers_keys_and_private_keys(monkeypatch):
    monkeypatch.setenv("CRAWLER_PASSWORD", "environment-secret")

    redacted = redact_sensitive_text(
        "Authorization: Bearer token\n"
        "X-Vault-Token: vault-secret\n"
        "password=plain-text environment-secret\n"
        "-----BEGIN PRIVATE KEY-----\nsecret\n-----END PRIVATE KEY-----",
        environment_secret_keys=["CRAWLER_PASSWORD"],
    )

    assert "token" not in redacted
    assert "vault-secret" not in redacted
    assert "plain-text" not in redacted
    assert "environment-secret" not in redacted
    assert "BEGIN PRIVATE KEY" not in redacted


def test_sanitize_traceback_truncates_after_redaction():
    text = "password=plain " + "x" * 9000

    sanitized = sanitize_traceback(text)

    assert "plain" not in sanitized
    assert sanitized.endswith("\n...[traceback truncated]")
