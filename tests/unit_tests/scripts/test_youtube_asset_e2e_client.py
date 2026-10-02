from __future__ import annotations

import pytest

from fast_domain.scripts import _youtube_asset_e2e_client as script


class _FakeDeleteResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = ""

    def json(self):
        return self._payload


class _FakeDeleteClient:
    """Fake httpx.Client whose DELETEs replay a fixed status sequence, holding the last."""

    def __init__(self, status_codes: list[int]) -> None:
        self._status_codes = list(status_codes)
        self.calls = 0

    def delete(self, path, **kwargs):
        index = min(self.calls, len(self._status_codes) - 1)
        status_code = self._status_codes[index]
        self.calls += 1
        return _FakeDeleteResponse(status_code, {"item": {}, "file_deleted": True})


def test_delete_youtube_download_succeeds_without_retry_on_first_200() -> None:
    client = _FakeDeleteClient([200])

    result = script.delete_youtube_download(client, asset_id=7)

    assert result == {"item": {}, "file_deleted": True}
    assert client.calls == 1


def test_delete_youtube_download_retries_past_transient_409(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(script.time, "sleep", lambda delay: sleeps.append(delay))
    client = _FakeDeleteClient([409, 409, 200])

    result = script.delete_youtube_download(client, asset_id=7)

    assert result == {"item": {}, "file_deleted": True}
    assert client.calls == 3
    assert sleeps == [
        script.DOWNLOAD_DELETE_RETRY_DELAY_SECONDS,
        script.DOWNLOAD_DELETE_RETRY_DELAY_SECONDS,
    ]


def test_delete_youtube_download_raises_with_wait_time_after_exhausting_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(script.time, "sleep", lambda delay: None)
    client = _FakeDeleteClient([409])

    with pytest.raises(script.CheckFailure, match=r"retried up to 10 attempts over 4\.5s"):
        script.delete_youtube_download(client, asset_id=7)

    assert client.calls == script.DOWNLOAD_DELETE_RETRY_ATTEMPTS
