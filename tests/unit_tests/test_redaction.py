import json
import random
import re
import sys
from time import perf_counter

import pytest

import fast_domain.redaction as redaction_module
from fast_domain.config import config
from fast_domain.errorlog.config import ErrorLogConfig
from fast_domain.invoke.result_sanitization import sanitize_task_result
from fast_domain.redaction import (
    DEFAULT_SECRET_KEY_MARKERS,
    DEFAULT_SECRET_KEY_NAMES_PATTERN,
    DEFAULT_SECRET_KEY_PATTERN,
    DEFAULT_X_HEADER_SECRET_KEY_PATTERN,
    has_default_secret_key_marker,
    redact_sensitive_text,
    sanitize_traceback,
)


def test_default_secret_key_pattern_is_composed_from_its_published_parts():
    assert DEFAULT_SECRET_KEY_PATTERN == (
        f"{DEFAULT_SECRET_KEY_NAMES_PATTERN}|{DEFAULT_X_HEADER_SECRET_KEY_PATTERN}"
    )


def test_default_secret_key_markers_occur_in_every_text_the_default_pattern_matches():
    # The truncation tracker skips scanning text that contains none of these markers,
    # so a key the pattern matches without a marker would be missed there.
    fragments = ["", "x-", "X-", "my_", "api", "API", "_", "-", "key", "KEY", "token",
                 "secret", "pass", "word", "wd", "pwd", "id", "auth"]
    rng = random.Random(20261009)
    samples = ["apikey", "api_key", "api-key", "password", "passwd", "pwd", "x-api-key"]
    samples += ["".join(rng.choice(fragments) for _ in range(rng.randint(1, 4))) for _ in range(20000)]
    pattern = re.compile(DEFAULT_SECRET_KEY_PATTERN, re.IGNORECASE)

    matched = [sample for sample in samples if pattern.search(sample) is not None]

    assert len(matched) > 1000
    for sample in matched:
        assert any(marker in sample.lower() for marker in DEFAULT_SECRET_KEY_MARKERS), sample


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("pa\u017f\u017fword", True),
        ("ap\u0131key", True),
        ("to\u212aen", True),
        ("\u017fecret", True),
        ("PASSWORD", True),
        ("diagnostic", False),
    ],
)
def test_default_secret_key_marker_prefilter_matches_regex_case_folding(text, expected):
    assert has_default_secret_key_marker(text) is expected


def test_default_secret_key_marker_initials_cover_every_case_folded_initial():
    # The prefilter's literal initial-character class must accept exactly the characters
    # that re.IGNORECASE equates with some marker's first letter. Only cased characters
    # can be case-equivalent to an ASCII letter, so scan those.
    initials = sorted({marker[0] for marker in DEFAULT_SECRET_KEY_MARKERS})
    case_folded = re.compile("[" + "".join(map(re.escape, initials)) + "]", re.IGNORECASE)
    literal = redaction_module._DEFAULT_SECRET_KEY_MARKER_INITIAL_PATTERN

    mismatches = []
    for code_point in range(sys.maxunicode + 1):
        char = chr(code_point)
        if char.lower() == char and char.upper() == char:
            continue
        if (case_folded.fullmatch(char) is None) is not (literal.fullmatch(char) is None):
            mismatches.append(ascii(char))

    assert mismatches == []


def test_default_secret_key_marker_prefilter_never_rejects_a_case_folded_marker():
    # Non-ASCII text takes the initial-character shortcut; it must accept every spelling
    # that the case-insensitive marker regex accepts, including folded first letters.
    marker_regex = re.compile(
        "|".join(re.escape(marker) for marker in DEFAULT_SECRET_KEY_MARKERS), re.IGNORECASE
    )
    folds = ["ſ", "ı", "İ", "K", "ß", "µ"]
    samples = []
    for marker in DEFAULT_SECRET_KEY_MARKERS:
        for index in range(len(marker)):
            for fold in folds + [marker[index].upper()]:
                samples.append("日本 " + marker[:index] + fold + marker[index + 1 :])

    for sample in samples:
        assert has_default_secret_key_marker(sample) is (
            marker_regex.search(sample) is not None
        ), ascii(sample)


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


def test_redact_sensitive_text_preserves_secret_header_key_outputs():
    assert redact_sensitive_text("X-Api-Key: v") == "X-Api-Key: [REDACTED]"
    assert redact_sensitive_text("x-auth-token=v") == "x-auth-token=[REDACTED]"
    assert redact_sensitive_text("my-x-secret: v") == "my-x-secret: [REDACTED]"
    assert redact_sensitive_text("my-x-custom-key: v") == "my-x-custom-key: [REDACTED]"
    assert redact_sensitive_text("ax-key=1") == "ax-key=[REDACTED]"
    assert redact_sensitive_text("foo_x-key: v") == "foo_x-key: [REDACTED]"
    assert redact_sensitive_text("9x-key:v") == "9x-key:[REDACTED]"
    assert redact_sensitive_text("-----X-KEY=value") == "-----X-KEY=[REDACTED]"
    assert redact_sensitive_text("api_key=v") == "api_key=[REDACTED]"


def test_redact_sensitive_text_masks_query_credentials_and_preserves_url_structure():
    assert redact_sensitive_text(
        "<HttpError 403 when requesting https://api.example.test/videos?key=SECRET&part=snippet>"
    ) == "<HttpError 403 when requesting https://api.example.test/videos?key=[REDACTED]&part=snippet>"
    assert redact_sensitive_text(
        "<HttpError 403 when requesting https://api.example.test/videos?part=snippet&id=abc&key=SECRET&alt=json>"
    ) == "<HttpError 403 when requesting https://api.example.test/videos?part=snippet&id=abc&key=[REDACTED]&alt=json>"
    assert redact_sensitive_text("https://api.example.test/?api_key=SECRET&part=snippet") == (
        "https://api.example.test/?api_key=[REDACTED]&part=snippet"
    )


def test_redact_sensitive_text_keeps_query_parameters_after_redaction():
    assert redact_sensitive_text("https://example.test/?access_token=SECRET&id=abc#frag") == (
        "https://example.test/?access_token=[REDACTED]&id=abc#frag"
    )
    assert redact_sensitive_text("https://example.test/?X-Amz-Signature=SECRET&a=1") == (
        "https://example.test/?X-Amz-Signature=[REDACTED]&a=1"
    )
    assert redact_sensitive_text("https://example.test/#access_token=SECRET&state=s") == (
        "https://example.test/#access_token=[REDACTED]&state=s"
    )


def test_redact_sensitive_text_query_credentials_apply_with_custom_secret_pattern():
    assert redact_sensitive_text(
        "https://example.test/?key=SECRET&part=snippet",
        secret_key_pattern="credential",
        extra_patterns=(),
        environment_secret_keys=(),
    ) == "https://example.test/?key=[REDACTED]&part=snippet"


@pytest.mark.parametrize(
    "url",
    [
        "https://user:secret@db.example.com/path?mode=fast",
        "https://user:secret@db.example.com:5432/path?mode=fast",
        "https://user:secret@redis/path?mode=fast",
        "https://user:secret@localhost:5432/path?mode=fast",
        "https://user:secret@127.0.0.1/path?mode=fast",
        "https://user:secret@127.0.0.1:5432/path?mode=fast",
        "https://user:secret@[::1]/path?mode=fast",
        "https://user:secret@[::1]:5432/path?mode=fast",
    ],
)
def test_redact_sensitive_text_masks_url_userinfo_for_all_host_forms(url):
    assert redact_sensitive_text(url) == url.replace(":secret@", ":[REDACTED]@")


def test_redact_sensitive_text_masks_percent_encoded_url_password():
    assert redact_sensitive_text("https://user:p%40ss%3Aword@redis/path") == (
        "https://user:[REDACTED]@redis/path"
    )


def test_redact_sensitive_text_masks_url_userinfo_without_password():
    assert redact_sensitive_text("https://bearer-token@redis:6379/path") == (
        "https://[REDACTED]@redis:6379/path"
    )


def test_redact_sensitive_text_url_userinfo_rule_applies_with_custom_secret_pattern():
    assert redact_sensitive_text(
        "https://user:secret@redis/path",
        secret_key_pattern="credential",
        extra_patterns=(),
        environment_secret_keys=(),
    ) == "https://user:[REDACTED]@redis/path"


def test_sanitize_traceback_masks_url_userinfo():
    assert sanitize_traceback("Traceback: failed to connect to https://user:secret@localhost:5432/db") == (
        "Traceback: failed to connect to https://user:[REDACTED]@localhost:5432/db"
    )


def test_redact_sensitive_text_preserves_query_credential_and_plain_email_behavior():
    assert redact_sensitive_text("https://redis/?password=secret&mode=fast") == (
        "https://redis/?password=[REDACTED]&mode=fast"
    )
    assert redact_sensitive_text("contact user@example.com") == "contact [REDACTED]"


def test_redact_sensitive_text_does_not_treat_plain_key_names_as_query_credentials():
    assert redact_sensitive_text("/p?cache_key=1&primary_key=2&monkey=3") == (
        "/p?cache_key=1&primary_key=2&monkey=3"
    )
    assert redact_sensitive_text("key=foo") == "key=foo"


def test_sanitize_traceback_masks_query_credentials():
    traceback_text = "Traceback: <HttpError 403 when requesting https://api.example.test/?key=SECRET&alt=json>"

    assert sanitize_traceback(traceback_text) == (
        "Traceback: <HttpError 403 when requesting https://api.example.test/?key=[REDACTED]&alt=json>"
    )


def test_errorlog_secret_key_pattern_uses_redaction_default():
    assert ErrorLogConfig().secret_key_pattern == DEFAULT_SECRET_KEY_PATTERN


def test_redact_sensitive_text_handles_explicit_default_secret_pattern_quickly():
    text = "x-" * (256 * 1024 // 2)
    settings_pattern = ErrorLogConfig().secret_key_pattern
    started = perf_counter()

    redacted = redact_sensitive_text(
        text,
        secret_key_pattern=settings_pattern,
        extra_patterns=(),
        environment_secret_keys=(),
    )

    assert redacted == text
    assert perf_counter() - started < 2


def test_redact_sensitive_text_preserves_complete_and_incomplete_pem_outputs():
    complete = "before\n-----BEGIN PRIVATE KEY-----\nsecret\n-----END PRIVATE KEY-----\nafter"
    incomplete = "before\n-----BEGIN PRIVATE KEY-----\nsecret"

    assert redact_sensitive_text(complete) == "before\n[REDACTED PEM]\nafter"
    assert redact_sensitive_text(incomplete) == incomplete


def test_redact_sensitive_text_preserves_exact_sql_block_output():
    assert redact_sensitive_text("prefix [SQL: SELECT 1]") == "prefix [SQL: REDACTED]"
    assert redact_sensitive_text("[parameters: {'bio': 'see [1]', 'secret': 'value'}]") == "[parameters: REDACTED]"
    assert redact_sensitive_text("prefix [SQL: SELECT 1]\r\nnext") == "prefix [SQL: REDACTED]\r\nnext"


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


@pytest.mark.parametrize(
    ("name", "text"),
    [
        pytest.param(
            "repeated x prefixes",
            "x-" * (64 * 1024 // 2),
            id="repeated-x-prefixes",
        ),
        pytest.param(
            "repeated incomplete PEM headers",
            "-----BEGIN KEY-----" * (256 * 1024 // 19),
            id="repeated-incomplete-pem-headers",
        ),
        pytest.param(
            "repeated SQL tokens on one line",
            "[SQL:" * (256 * 1024 // 5),
            id="repeated-sql-tokens-one-line",
        ),
        pytest.param(
            "repeated parameters tokens on one line",
            "[parameters:" * (256 * 1024 // 12),
            id="repeated-parameters-tokens-one-line",
        ),
        pytest.param(
            "long x prefix value",
            "x-" + "a" * (64 * 1024),
            id="long-x-prefix-value",
        ),
        pytest.param(
            "repeated authorization headers",
            "authorization " * (64 * 1024 // 14),
            id="repeated-authorization-headers",
        ),
        pytest.param(
            "long argon2 value",
            "$argon2" + "a" * (64 * 1024),
            id="long-argon2-value",
        ),
        pytest.param(
            "repeated api key tokens",
            "api_key" * (64 * 1024 // 7),
            id="repeated-api-key-tokens",
        ),
        pytest.param(
            "long query credential value",
            "&key=" + "a" * (64 * 1024),
            id="long-query-credential-value",
        ),
        pytest.param(
            "repeated incomplete query credentials",
            "?key" * (64 * 1024 // 4),
            id="repeated-incomplete-query-credentials",
        ),
        pytest.param(
            "repeated incomplete email-like values",
            "a@1" * (64 * 1024 // 3),
            id="repeated-incomplete-email-values",
        ),
        pytest.param(
            "repeated incomplete email domains",
            "a@" + "b." * (64 * 1024 // 2),
            id="repeated-incomplete-email-domains",
        ),
        pytest.param(
            "repeated SQL tokens on separate lines",
            "[SQL:\n" * (64 * 1024 // 6),
            id="repeated-sql-tokens-separate-lines",
        ),
    ],
)
def test_redact_sensitive_text_handles_reported_scaling_inputs_quickly(name, text):
    started = perf_counter()

    redact_sensitive_text(text)

    assert perf_counter() - started < 2, name


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"password": "json-secret"}', '{"password": "[REDACTED]"}'),
        ("{'token': 'repr-secret'}", "{'token': '[REDACTED]'}"),
        ('{"password"  :  "spaced-secret"}', '{"password"  :  "[REDACTED]"}'),
        ("{'password' : \"mixed-secret\"}", "{'password' : \"[REDACTED]\"}"),
        (
            r'{"password": "value with \"escaped\" quotes"}',
            '{"password": "[REDACTED]"}',
        ),
        (
            r"{'password': 'value with \'escaped\' quotes'}",
            "{'password': '[REDACTED]'}",
        ),
        ('password = "quoted-secret"', 'password = "[REDACTED]"'),
    ],
)
def test_redact_sensitive_text_masks_quoted_sensitive_key_values(text, expected):
    assert redact_sensitive_text(text) == expected


def test_redact_sensitive_text_masks_quoted_custom_sensitive_key_values():
    assert redact_sensitive_text(
        "{'credential' : 'custom-secret'}",
        secret_key_pattern="credential",
        extra_patterns=(),
        environment_secret_keys=(),
    ) == "{'credential' : '[REDACTED]'}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('error: password="SECRET', 'error: password="[REDACTED]'),
        ("error: token='SECRET", "error: token='[REDACTED]"),
        (
            'password="SECRET more words',
            'password="[REDACTED]',
        ),
        (
            "password='multi-line secret\nsecond line",
            "password='[REDACTED]",
        ),
        (
            'password="SECRET\\',
            'password="[REDACTED]',
        ),
        (
            'password="multi-line secret\nsecond line"',
            'password="[REDACTED]"',
        ),
        (
            "token=bare-secret, next=value",
            "token=[REDACTED], next=value",
        ),
    ],
)
def test_redact_sensitive_text_masks_unterminated_quoted_values(
    text,
    expected,
):
    assert redact_sensitive_text(text) == expected


def test_redact_sensitive_text_masks_unterminated_custom_sensitive_key_value():
    assert redact_sensitive_text(
        "credential='custom-secret",
        secret_key_pattern="credential",
        extra_patterns=(),
        environment_secret_keys=(),
    ) == "credential='[REDACTED]"


@pytest.mark.parametrize(
    "text",
    [
        "password='secret " * 12_000 + "password='last-secret",
        'password="safe" password=\'safe\' ' * 8_000 + 'password="last-secret',
        'password="' + "\\" * 200_000,
        'password="' + "x" * 199_990 + "\\",
    ],
    ids=[
        "repeated-sensitive-key",
        "alternating-quote-types",
        "long-escape-run",
        "trailing-backslash",
    ],
)
def test_redact_sensitive_text_handles_unterminated_quoted_adversarial_inputs_quickly(
    text,
):
    assert len(text) >= 200_000
    started = perf_counter()

    redacted = redact_sensitive_text(text)

    assert "last-secret" not in redacted
    assert perf_counter() - started < 2


def test_redact_sensitive_text_handles_adversarial_escaped_quotes_quickly():
    text = '"password":"' + r'\"' * 100_000
    started = perf_counter()

    redact_sensitive_text(text)

    assert perf_counter() - started < 2


@pytest.mark.parametrize(
    ("key", "value", "is_sensitive"),
    [
        ("access_token", "access-value", True),
        ("api_key", "api-value", True),
        ("x-api-key", "x-api-value", True),
        ("password", "password-value", True),
        ("user_password", "user-password-value", True),
        ("input_tokens", 1200, False),
        ("token_count", 3, False),
        ("tokens_used", 4, False),
        ("password_hint", "diagnostic-value", False),
    ],
)
def test_structured_and_text_key_redaction_have_matching_suffix_semantics(
    key,
    value,
    is_sensitive,
    monkeypatch,
):
    monkeypatch.setattr(
        config.errorlog,
        "secret_key_pattern",
        DEFAULT_SECRET_KEY_PATTERN,
    )

    structured_value = sanitize_task_result({key: value})[key]
    text_value = json.loads(redact_sensitive_text(json.dumps({key: value})))[key]
    expected_value = "[REDACTED]" if is_sensitive else value

    assert structured_value == expected_value
    assert text_value == expected_value
    if not is_sensitive:
        assert type(structured_value) is type(value)


def test_custom_secret_key_pattern_has_matching_structured_and_text_semantics(
    monkeypatch,
):
    monkeypatch.setattr(
        config.errorlog,
        "secret_key_pattern",
        "credential|session[_-]?id",
    )
    result = {
        "service_credential": "credential-value",
        "session-id": "session-value",
        "credential_hint": "diagnostic-value",
    }

    structured_result = sanitize_task_result(result)
    text_result = json.loads(redact_sensitive_text(json.dumps(result)))

    assert structured_result == {
        "service_credential": "[REDACTED]",
        "session-id": "[REDACTED]",
        "credential_hint": "diagnostic-value",
    }
    assert text_result == structured_result


def test_nested_user_password_is_masked_by_structured_and_text_paths(monkeypatch):
    monkeypatch.setattr(
        config.errorlog,
        "secret_key_pattern",
        DEFAULT_SECRET_KEY_PATTERN,
    )
    result = {"user": {"user_password": "nested-password-value"}}
    expected = {"user": {"user_password": "[REDACTED]"}}

    assert sanitize_task_result(result) == expected
    assert json.loads(redact_sensitive_text(json.dumps(result))) == expected
