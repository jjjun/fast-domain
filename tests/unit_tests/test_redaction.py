from time import perf_counter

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


def test_redact_sensitive_text_masks_password_hashes_without_a_keyword_marker():
    redacted = redact_sensitive_text(
        "argon2: $argon2id$v=19$m=65536,t=3,p=4$c29tZXNhbHQ$aGFzaGVkdmFsdWU\n"
        "bcrypt: $2b$12$KIXQeE9L1z5Y7v1z5Y7v1uQeE9L1z5Y7v1z5Y7v1z5Y7v1z5Y7v1u\n"
        "scrypt: $scrypt$ln=15,r=8,p=1$c29tZXNhbHQ$aGFzaGVkdmFsdWU"
    )

    assert "c29tZXNhbHQ" not in redacted
    assert "KIXQeE9L1z5Y7v1z5Y7v1uQeE9L1z5Y7v1z5Y7v1z5Y7v1z5Y7v1u" not in redacted
    assert redacted.count("[REDACTED]") == 3


def test_redact_sensitive_text_strips_sqlalchemy_sql_and_parameters_blocks():
    text = (
        "(sqlite3.IntegrityError) UNIQUE constraint failed: auth_users.email\n"
        "[SQL: INSERT INTO auth_users (id, email, hashed_password) VALUES (?, ?, ?)]\n"
        "[parameters: ('11111111-1111-1111-1111-111111111111', 'a@example.com', "
        "'$argon2id$v=19$m=65536,t=3,p=4$c29tZXNhbHQ$aGFzaGVkdmFsdWU')]\n"
        "(Background on this error at: https://sqlalche.me/e/20/gkpj)"
    )

    redacted = redact_sensitive_text(text)

    assert "c29tZXNhbHQ" not in redacted
    assert "a@example.com" not in redacted
    assert "INSERT INTO auth_users" not in redacted
    assert "[SQL: REDACTED]" in redacted
    assert "[parameters: REDACTED]" in redacted


def test_redact_sensitive_text_strips_parameters_block_when_hash_is_not_last():
    # Column order in auth_users puts hashed_password before later columns
    # (is_active, display_name, bio, ...); a hash redaction that terminates the
    # block early would leak everything after it.
    text = (
        "[parameters: {'hashed_password': "
        "'$argon2id$v=19$m=1$c2FsdA$ZGlnZXN0', 'email': 'a@b.test', 'bio': 'leaks'}]"
    )

    redacted = redact_sensitive_text(text)

    assert redacted == "[parameters: REDACTED]"
    assert "a@b.test" not in redacted
    assert "leaks" not in redacted


def test_redact_sensitive_text_strips_parameters_block_containing_a_bracket_in_a_value():
    text = "[parameters: {'bio': 'see [1]', 'email': 'a@b.test', 'secret_note': 'still here'}]"

    redacted = redact_sensitive_text(text)

    assert redacted == "[parameters: REDACTED]"
    assert "a@b.test" not in redacted
    assert "still here" not in redacted


def test_redact_sensitive_text_masks_emails_on_a_postgres_detail_line():
    text = "DETAIL:  Key (tenant, email)=(default, victim@example.com) already exists."

    redacted = redact_sensitive_text(text)

    assert "victim@example.com" not in redacted
    assert "[REDACTED]" in redacted


def test_redact_sensitive_text_masks_emails_without_changing_surrounding_text():
    assert redact_sensitive_text("a@b.test") == "[REDACTED]"
    assert redact_sensitive_text("before a@b.test after") == "before [REDACTED] after"
    assert redact_sensitive_text("<a@b.test>") == "<[REDACTED]>"
    assert redact_sensitive_text("to=a.b+c@d.example,") == "to=[REDACTED],"
    assert redact_sensitive_text("a@b.test and c@d.example") == "[REDACTED] and [REDACTED]"


def test_redact_sensitive_text_handles_long_unbroken_runs_quickly():
    text = "x" * 200_000

    started = perf_counter()
    assert redact_sensitive_text(text) == text
    assert redact_sensitive_text(text + "@") == text + "@"

    assert perf_counter() - started < 2
