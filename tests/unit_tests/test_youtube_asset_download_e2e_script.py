from __future__ import annotations

import argparse
from datetime import date

import pytest

from fast_domain.scripts import youtube_asset_download_e2e as script
from fast_domain.scripts._asset_e2e_client import CheckFailure as ClientCheckFailure
from fast_domain.scripts._asset_e2e_client import (
    parse_json_stdout,
    wait_for_download_status,
)


def test_parse_modes_deduplicates_and_preserves_order() -> None:
    assert script.parse_modes("normal,audio_only,normal,split_av") == [
        "normal",
        "audio_only",
        "split_av",
    ]


def test_parse_modes_expands_all() -> None:
    assert script.parse_modes("normal,all,normal") == list(
        script.DOWNLOAD_MODE_URL_FIELDS
    )


def test_parse_modes_rejects_unknown_mode() -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        script.parse_modes("normal,unknown")


def test_config_from_args_uses_default_sample_url() -> None:
    parser = script.build_parser()
    args = parser.parse_args([])

    config = script.config_from_args(args)

    assert config.youtube_url == script.SAMPLE_YOUTUBE_URLS[0]


def test_config_from_args_can_select_second_sample_url() -> None:
    parser = script.build_parser()
    args = parser.parse_args(["--sample-index", "2"])

    config = script.config_from_args(args)

    assert config.youtube_url == script.SAMPLE_YOUTUBE_URLS[1]


def test_config_from_args_prefers_explicit_youtube_url() -> None:
    parser = script.build_parser()
    args = parser.parse_args(
        [
            "--sample-index",
            "2",
            "--youtube-url",
            "https://www.youtube.com/watch?v=explicit",
        ]
    )

    config = script.config_from_args(args)

    assert config.youtube_url == "https://www.youtube.com/watch?v=explicit"


def test_ytdlp_version_age_days_parses_release_date() -> None:
    assert script._yt_dlp_version_age_days(
        "2026.01.01", today=date(2026, 4, 2)
    ) == 91


def test_ensure_youtube_download_ready_rejects_stale_ytdlp(monkeypatch) -> None:
    runtime_info = {
        "app": {"root_path": "C:/project"},
        "assets": {
            "youtube_download": {
                "enabled": True,
                "status": "ok",
                "tools": [
                    {
                        "name": "yt-dlp",
                        "resolved_path": "C:/tools/yt-dlp.exe",
                        "version": "2026.01.01",
                    },
                    {
                        "name": "node",
                        "resolved_path": "C:/tools/node.exe",
                        "version": "v26.5.0",
                    },
                    {
                        "name": "yt-dlp-ejs",
                        "resolved_path": None,
                        "version": "0.8.0",
                    },
                ],
            }
        },
    }
    response = type(
        "Response",
        (),
        {"status_code": 200, "json": lambda self: runtime_info},
    )()
    client = type(
        "Client",
        (),
        {
            "base_url": "http://localhost:8111",
            "get": lambda self, *_args, **_kwargs: response,
        },
    )()
    monkeypatch.setattr(script, "_yt_dlp_version_age_days", lambda _version: 91)

    with pytest.raises(script.CheckFailure, match="update yt-dlp"):
        script.ensure_youtube_download_ready(client)


def test_ensure_youtube_download_ready_names_failing_tool() -> None:
    runtime_info = {
        "app": {"root_path": "C:/project"},
        "assets": {
            "youtube_download": {
                "enabled": True,
                "status": "unavailable",
                "tools": [
                    {
                        "name": "yt-dlp",
                        "resolved_path": "C:/tools/yt-dlp.exe",
                        "status": "ok",
                        "error": "",
                    },
                    {
                        "name": "ffmpeg",
                        "resolved_path": None,
                        "status": "unavailable",
                        "error": "Version check timed out after 3s",
                    },
                ],
            }
        },
    }
    response = type(
        "Response",
        (),
        {"status_code": 200, "json": lambda self: runtime_info},
    )()
    client = type(
        "Client",
        (),
        {
            "base_url": "http://localhost:8111",
            "get": lambda self, *_args, **_kwargs: response,
        },
    )()

    with pytest.raises(
        script.CheckFailure,
        match=r"failing_tools=\[ffmpeg: status=unavailable error=Version check timed out after 3s\]",
    ):
        script.ensure_youtube_download_ready(client)


class _FakeDownloadRequestResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = ""

    def json(self):
        return self._payload


class _FakeDownloadRequestClient:
    """Fake httpx.Client covering download-request, cancel, and asset re-reads."""

    def __init__(
        self,
        *,
        task_log_id: int | None = 42,
        arq_job_id: str | None = "job-123",
        status: str | None = "queued",
        persisted_task_log_id: object = "__unset__",
        persisted_arq_job_id: object = "__unset__",
    ) -> None:
        self._task_log_id = task_log_id
        self._arq_job_id = arq_job_id
        self._status = status
        self._persisted_task_log_id_override = persisted_task_log_id
        self._persisted_arq_job_id_override = persisted_arq_job_id
        self._download_task_log_id: int | None = None
        self._download_arq_job_id: str | None = None
        self._download_status = "none"
        self.requests: list[str] = []

    def post(self, path, **kwargs):
        self.requests.append(f"POST {path}")
        self._download_task_log_id = self._task_log_id
        self._download_arq_job_id = self._arq_job_id
        self._download_status = "queued"
        return _FakeDownloadRequestResponse(
            200,
            {
                "item": {},
                "task_log_id": self._task_log_id,
                "arq_job_id": self._arq_job_id,
                "status": self._status,
            },
        )

    def patch(self, path, json=None, **kwargs):
        self.requests.append(f"PATCH {path}")
        assert json == {"download_requested": False}
        self._download_task_log_id = None
        self._download_arq_job_id = None
        self._download_status = "none"
        return _FakeDownloadRequestResponse(200, {"item": self._item()})

    def get(self, path, **kwargs):
        self.requests.append(f"GET {path}")
        return _FakeDownloadRequestResponse(200, {"item": self._item()})

    def _item(self) -> dict:
        task_log_id = (
            self._download_task_log_id
            if self._persisted_task_log_id_override == "__unset__"
            else self._persisted_task_log_id_override
        )
        arq_job_id = (
            self._download_arq_job_id
            if self._persisted_arq_job_id_override == "__unset__"
            else self._persisted_arq_job_id_override
        )
        return {
            "download_task_log_id": task_log_id,
            "download_arq_job_id": arq_job_id,
            "download_status": self._download_status,
        }


def test_check_download_request_and_cancel_happy_path() -> None:
    client = _FakeDownloadRequestClient()

    script.check_download_request_and_cancel(client, asset_id=7)

    assert client.requests == [
        "POST /assets/youtubes/7/download-request",
        "GET /assets/items/7",
        "PATCH /assets/youtubes/7/download",
        "GET /assets/items/7",
    ]


def test_check_download_request_and_cancel_rejects_missing_task_log_id() -> None:
    client = _FakeDownloadRequestClient(task_log_id=None)

    with pytest.raises(script.CheckFailure, match="task_log_id"):
        script.check_download_request_and_cancel(client, asset_id=7)


def test_check_download_request_and_cancel_rejects_missing_arq_job_id() -> None:
    client = _FakeDownloadRequestClient(arq_job_id=None)

    with pytest.raises(script.CheckFailure, match="arq_job_id"):
        script.check_download_request_and_cancel(client, asset_id=7)


def test_check_download_request_and_cancel_rejects_unpersisted_task_log_id() -> None:
    client = _FakeDownloadRequestClient(persisted_task_log_id=999)

    with pytest.raises(script.CheckFailure, match="download_task_log_id was not persisted"):
        script.check_download_request_and_cancel(client, asset_id=7)


def test_check_download_request_and_cancel_rejects_unpersisted_arq_job_id() -> None:
    client = _FakeDownloadRequestClient(persisted_arq_job_id="stale-job")

    with pytest.raises(script.CheckFailure, match="download_arq_job_id was not persisted"):
        script.check_download_request_and_cancel(client, asset_id=7)


def test_check_download_request_and_cancel_rejects_status_not_cleared_after_cancel() -> None:
    client = _FakeDownloadRequestClient()
    original_patch = client.patch

    def _patch_without_clearing_status(path, json=None, **kwargs):
        response = original_patch(path, json=json, **kwargs)
        client._download_status = "queued"
        return response

    client.patch = _patch_without_clearing_status

    with pytest.raises(script.CheckFailure, match="download_status was not cleared"):
        script.check_download_request_and_cancel(client, asset_id=7)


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


def test_verify_download_urls_for_mode_requires_expected_fields() -> None:
    item = {
        "download_content_url": None,
        "download_audio_content_url": "/media/assets/1/download/audio",
        "download_video_content_url": "/media/assets/1/download/video",
    }

    assert script.verify_download_urls_for_mode(item, mode="split_av") == [
        "/media/assets/1/download/audio",
        "/media/assets/1/download/video",
    ]


def test_verify_download_urls_for_mode_rejects_stale_unexpected_field() -> None:
    item = {
        "download_content_url": "/media/assets/1/download",
        "download_audio_content_url": "/media/assets/1/download/audio",
        "download_video_content_url": None,
    }

    with pytest.raises(script.CheckFailure, match="should be empty"):
        script.verify_download_urls_for_mode(item, mode="audio_only")


class _FakeStatusResponse:
    def __init__(self, item: dict) -> None:
        self.status_code = 200
        self._item = item
        self.text = ""

    def json(self):
        return {"item": self._item}


class _FakeStatusClient:
    """Fake httpx.Client whose GETs replay a fixed status sequence, holding the last."""

    def __init__(self, statuses: list[str]) -> None:
        self._statuses = list(statuses)
        self.calls = 0

    def get(self, path, **kwargs):
        index = min(self.calls, len(self._statuses) - 1)
        status = self._statuses[index]
        self.calls += 1
        return _FakeStatusResponse({"download_status": status, "download_error": ""})


def test_wait_for_download_status_returns_once_terminal() -> None:
    client = _FakeStatusClient(["queued", "processing", "downloaded"])

    item = wait_for_download_status(
        client,
        asset_id=1,
        terminal_statuses={"downloaded", "failed"},
        timeout_seconds=5,
        poll_interval_seconds=0,
    )

    assert item["download_status"] == "downloaded"
    assert client.calls == 3


def test_wait_for_download_status_times_out() -> None:
    client = _FakeStatusClient(["queued"])

    with pytest.raises(ClientCheckFailure, match="did not reach"):
        wait_for_download_status(
            client,
            asset_id=1,
            terminal_statuses={"downloaded", "failed"},
            timeout_seconds=0.05,
            poll_interval_seconds=0.01,
        )


def test_parse_json_stdout_reads_last_non_empty_line() -> None:
    assert parse_json_stdout('noise\n{"purged_count": 1}\n') == {
        "purged_count": 1
    }


def test_verify_purge_result_accepts_target_file_deleted() -> None:
    script.verify_purge_result(
        {
            "retention_days": 0,
            "results": [
                {
                    "asset_id": 10,
                    "status": "purged",
                    "file_deleted": True,
                }
            ],
        },
        asset_id=10,
    )


def test_verify_purge_result_rejects_missing_file_delete() -> None:
    with pytest.raises(script.CheckFailure, match="file_deleted=true"):
        script.verify_purge_result(
            {
                "retention_days": 0,
                "results": [
                    {
                        "asset_id": 10,
                        "status": "purged",
                        "file_deleted": False,
                    }
                ],
            },
            asset_id=10,
        )


def test_run_download_delete_round_trip_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    monkeypatch.setattr(
        script, "create_youtube_asset", lambda _client, _config: calls.append("create") or 7
    )
    monkeypatch.setattr(
        script,
        "request_youtube_download",
        lambda _client, *, asset_id, mode: calls.append(f"request:{asset_id}:{mode}"),
    )
    monkeypatch.setattr(
        script,
        "wait_for_download_status",
        lambda _client, **_kwargs: calls.append("poll")
        or {"download_status": "downloaded", "download_content_url": "/media/1"},
    )
    monkeypatch.setattr(
        script,
        "verify_download_urls_for_mode",
        lambda _item, *, mode: calls.append("verify") or ["/media/1"],
    )
    monkeypatch.setattr(
        script, "probe_media_url", lambda _client, *, url, max_bytes: calls.append("probe") or 10
    )
    monkeypatch.setattr(
        script,
        "delete_youtube_download",
        lambda _client, *, asset_id: calls.append("delete") or {"file_deleted": True},
    )
    monkeypatch.setattr(
        script,
        "get_asset_item",
        lambda _client, *, asset_id: calls.append("get") or {"download_status": "none"},
    )
    monkeypatch.setattr(
        script,
        "expect_not_found",
        lambda _client, *, path_or_url, label: calls.append("not_found"),
    )
    monkeypatch.setattr(
        script, "soft_delete_asset", lambda _client, *, asset_id: calls.append("soft_delete")
    )
    monkeypatch.setattr(
        script, "purge_asset", lambda _client, *, asset_id: calls.append("purge")
    )

    script.run_download_delete_round_trip(object(), _check_config())

    assert calls == [
        "create",
        "request:7:normal",
        "poll",
        "verify",
        "probe",
        "delete",
        "get",
        "not_found",
        "soft_delete",
        "purge",
    ]


def test_run_download_delete_round_trip_cleans_up_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cleanup_calls: list[tuple[int, bool]] = []

    monkeypatch.setattr(script, "create_youtube_asset", lambda _client, _config: 9)
    monkeypatch.setattr(
        script, "request_youtube_download", lambda _client, *, asset_id, mode: None
    )
    monkeypatch.setattr(
        script,
        "wait_for_download_status",
        lambda _client, **_kwargs: {"download_status": "downloaded"},
    )
    monkeypatch.setattr(
        script, "verify_download_urls_for_mode", lambda _item, *, mode: []
    )
    monkeypatch.setattr(
        script,
        "delete_youtube_download",
        lambda _client, *, asset_id: {"file_deleted": False},
    )
    monkeypatch.setattr(
        script,
        "cleanup_asset_after_failure",
        lambda _client, _config, *, asset_id, soft_deleted: cleanup_calls.append(
            (asset_id, soft_deleted)
        ),
    )

    with pytest.raises(script.CheckFailure, match="file_deleted=true"):
        script.run_download_delete_round_trip(object(), _check_config())

    assert cleanup_calls == [(9, False)]


def _check_config(*, purge: bool = True, keep_on_failure: bool = False) -> script.CheckConfig:
    return script.CheckConfig(
        base_url="http://localhost:8111",
        email="admin@localhost",
        password="admin123",
        youtube_url=script.SAMPLE_YOUTUBE_URLS[0],
        modes=["normal"],
        title_prefix="test",
        timeout_seconds=30,
        media_probe_bytes=1024,
        purge=purge,
        keep_on_failure=keep_on_failure,
    )


def test_cleanup_asset_after_failure_soft_deletes_and_purges(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []

    monkeypatch.setattr(
        script,
        "soft_delete_asset",
        lambda client, *, asset_id: calls.append(("soft_delete", asset_id)),
    )
    monkeypatch.setattr(
        script,
        "purge_asset",
        lambda client, *, asset_id: calls.append(("purge", asset_id)),
    )

    script.cleanup_asset_after_failure(
        object(),
        _check_config(),
        asset_id=10,
        soft_deleted=False,
    )

    assert calls == [("soft_delete", 10), ("purge", 10)]


def test_cleanup_asset_after_failure_respects_keep_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []

    monkeypatch.setattr(
        script,
        "soft_delete_asset",
        lambda client, *, asset_id: calls.append(("soft_delete", asset_id)),
    )
    monkeypatch.setattr(
        script,
        "purge_asset",
        lambda client, *, asset_id: calls.append(("purge", asset_id)),
    )

    script.cleanup_asset_after_failure(
        object(),
        _check_config(keep_on_failure=True),
        asset_id=10,
        soft_deleted=False,
    )

    assert calls == []
