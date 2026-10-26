from __future__ import annotations

import pytest

from fast_domain.ytdlp.settings import YtdlpSettings


@pytest.mark.parametrize(
    "base_url",
    [
        "http://user:secret@127.0.0.1:4416",
        "http://secret@127.0.0.1:4416",
        "https://:secret@pot.internal:4416/prefix",
        "HTTP://user:secret@pot.internal",
        "user:secret@127.0.0.1:4416",
    ],
)
def test_po_token_provider_base_url_with_userinfo_is_detected(base_url):
    settings = YtdlpSettings(po_token_provider_base_url=base_url)

    assert settings.po_token_provider_base_url_has_userinfo


@pytest.mark.parametrize(
    "base_url",
    [
        "http://127.0.0.1:4416",
        "http://pot.internal:4416/",
        "http://pot.internal:4416/prefix@v1",
        "http://pot.internal:4416?next=a@b",
        "127.0.0.1:4416",
    ],
)
def test_po_token_provider_base_url_without_userinfo_is_not_flagged(base_url):
    settings = YtdlpSettings(po_token_provider_base_url=base_url)

    assert not settings.po_token_provider_base_url_has_userinfo


def test_default_po_token_provider_base_url_has_no_userinfo():
    assert not YtdlpSettings().po_token_provider_base_url_has_userinfo
