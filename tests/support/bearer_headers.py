"""``Authorization`` header values and the bearer token each of them carries.

Every reader of ``Authorization: Bearer`` is tested with this table: the
shared reader (``tests/unit_tests/test_auth_bearer.py``), the stream auth
resolver (``tests/unit_tests/test_auth_shared_rules.py``) and the MCP guard
(``tests/unit_tests/ai/test_guard_bearer_header.py``).
"""

import pytest

# (raw values of the Authorization headers, token or None)
BEARER_HEADER_CASES = [
    pytest.param([], None, id="no-header"),
    pytest.param([b""], None, id="empty-value"),
    pytest.param([b"Bearer abc"], "abc", id="bearer"),
    pytest.param([b"bearer abc"], "abc", id="lower-case-scheme"),
    pytest.param([b"BEARER abc"], "abc", id="upper-case-scheme"),
    pytest.param([b"bEaReR abc"], "abc", id="mixed-case-scheme"),
    pytest.param([b"Bearer  abc"], "abc", id="two-spaces"),
    pytest.param([b"Bearer abc  "], "abc", id="trailing-spaces"),
    pytest.param([b"Bearer \tabc\t"], "abc", id="tabs-around-token"),
    pytest.param([b"Bearer abc\r\n"], "abc", id="trailing-line-break"),
    pytest.param([b"Bearer \xa0abc\xa0"], "abc", id="no-break-spaces-around-token"),
    pytest.param([b"Bearer \x1fabc\x1c"], "abc", id="separator-controls-stripped"),
    pytest.param([b"Bearer \x85abc"], "abc", id="next-line-control-stripped"),
    pytest.param([b"Bearer \x00abc"], "\x00abc", id="nul-kept"),
    pytest.param([b"Bearer abc def"], "abc def", id="token-with-space"),
    pytest.param([b"Bearer abc\tdef"], "abc\tdef", id="token-with-tab"),
    pytest.param([b"Bearer Bearer abc"], "Bearer abc", id="scheme-twice"),
    pytest.param([b"Bearer \xe9t\xe9"], "\xe9t\xe9", id="latin-1-token"),
    pytest.param([b"Bearer a.b.c"], "a.b.c", id="jwt-shaped-token"),
    pytest.param([b"Bearer"], None, id="scheme-only"),
    pytest.param([b"Bearer "], None, id="scheme-and-space"),
    pytest.param([b"Bearer    "], None, id="scheme-and-spaces"),
    pytest.param([b"Bearer \t "], None, id="scheme-and-whitespace"),
    pytest.param([b"Bearer\tabc"], None, id="tab-after-scheme"),
    pytest.param([b"Bearer\xa0abc"], None, id="no-break-space-after-scheme"),
    pytest.param([b" Bearer abc"], None, id="leading-space"),
    pytest.param([b"\tBearer abc"], None, id="leading-tab"),
    pytest.param([b"Bearerabc"], None, id="no-separator"),
    pytest.param([b"Bearer:abc"], None, id="colon-separator"),
    pytest.param([b"Bearer,abc"], None, id="comma-separator"),
    pytest.param([b"Bearer=abc"], None, id="equals-separator"),
    pytest.param([b"Bearers abc"], None, id="longer-scheme"),
    pytest.param([b"xBearer abc"], None, id="scheme-with-prefix"),
    pytest.param([b"Basic dXNlcjpwYXNz"], None, id="basic-scheme"),
    pytest.param([b"Token abc"], None, id="token-scheme"),
    pytest.param([b"abc"], None, id="token-without-scheme"),
    pytest.param([b"Bearer first", b"Bearer second"], "first", id="two-headers"),
    pytest.param([b"Basic abc", b"Bearer abc"], None, id="bearer-in-second-header"),
    pytest.param([b"", b"Bearer abc"], None, id="empty-first-header"),
]


def bearer_scope(header_values: list[bytes], extra_headers=()) -> dict:
    """Return an HTTP scope with the given raw Authorization header values."""
    headers = [(b"authorization", value) for value in header_values]
    headers.extend(extra_headers)
    return {
        "type": "http",
        "method": "GET",
        "path": "/",
        "query_string": b"",
        "headers": headers,
    }
