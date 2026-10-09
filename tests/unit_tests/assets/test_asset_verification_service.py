from __future__ import annotations

import io
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from fast_domain.assets.models.asset_item import AssetType, AssetVerificationStatus
from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationResult,
    AssetVerificationService,
)
from fast_domain.exceptions import ValidationError


class FakeFFprobeProcess:
    def __init__(
        self,
        *,
        stdout: bytes = b"{}",
        stderr: bytes = b"",
        returncode: int = 0,
        wait_until_killed: bool = False,
    ):
        self.stdout = io.BytesIO(stdout)
        self.stderr = io.BytesIO(stderr)
        self.returncode = returncode
        self.wait_until_killed = wait_until_killed
        self.killed = False
        self._waited = False

    def poll(self):
        return self.returncode if self._waited else None

    def wait(self, timeout=None):
        if self.wait_until_killed and not self.killed:
            raise subprocess.TimeoutExpired(cmd="ffprobe", timeout=timeout)
        self._waited = True
        return self.returncode

    def kill(self):
        self.killed = True


def test_verify_assets_balanced_uses_balanced_mixin_with_source(monkeypatch):
    service = AssetVerificationService(session=MagicMock())
    candidate_calls = []
    verified_calls = []

    def fake_list_candidate_ids(*, mode, limit, **kwargs):
        candidate_calls.append((mode, limit, kwargs))
        return [1, 2] if mode == "new" else [3, 4]

    def fake_verify_asset(asset_id, *, source="manual"):
        verified_calls.append((asset_id, source))
        return AssetVerificationResult(
            asset_id=asset_id,
            status="verified",
            source=source,
            updated_fields=[],
            verified_metadata={},
            diff_metadata={},
        )

    monkeypatch.setattr(service, "list_candidate_ids", fake_list_candidate_ids)
    monkeypatch.setattr(service, "verify_asset", fake_verify_asset)

    results = service.verify_assets_balanced(limit=4, source="unit")

    assert candidate_calls == [("new", 2, {}), ("stale", 2, {})]
    assert verified_calls == [(1, "unit"), (2, "unit"), (3, "unit"), (4, "unit")]
    assert [result.asset_id for result in results] == [1, 2, 3, 4]


def test_run_ffprobe_uses_allowlisted_env_and_local_file_protocols(
    monkeypatch, tmp_path
):
    from fast_domain.assets.services import asset_verification_service

    monkeypatch.setenv("FAST_DOMAIN_TEST_SECRET", "sentinel-secret")
    monkeypatch.setenv("SYSTEMROOT", r"C:\Windows")
    file_path = tmp_path / "media.mp4"
    file_path.write_bytes(b"media")
    process = FakeFFprobeProcess(stdout=b'{"format": {"duration": "1"}}')

    with patch.object(
        asset_verification_service.subprocess,
        "Popen",
        return_value=process,
    ) as popen:
        payload = AssetVerificationService(session=MagicMock())._run_ffprobe(file_path)

    command = popen.call_args.args[0]
    environment = popen.call_args.kwargs["env"]
    assert payload == {"format": {"duration": "1"}}
    assert command[command.index("-protocol_whitelist") + 1] == "file"
    assert str(file_path) == command[-1]
    assert "FAST_DOMAIN_TEST_SECRET" not in environment
    assert environment["SYSTEMROOT"] == r"C:\Windows"
    assert not {"HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "NO_PROXY", "no_proxy"} & environment.keys()


def test_run_ffprobe_kills_process_when_stdout_exceeds_limit(monkeypatch, tmp_path):
    from fast_domain.assets.services import asset_verification_service

    monkeypatch.setattr(
        asset_verification_service, "_FFPROBE_STDOUT_MAX_BYTES", 8
    )
    file_path = tmp_path / "media.mp4"
    file_path.write_bytes(b"media")
    process = FakeFFprobeProcess(stdout=b"x" * 9, wait_until_killed=True)

    with patch.object(
        asset_verification_service.subprocess,
        "Popen",
        return_value=process,
    ):
        with pytest.raises(ValidationError, match="ffprobe stdout exceeded"):
            AssetVerificationService(session=MagicMock())._run_ffprobe(file_path)

    assert process.killed is True


def test_run_ffprobe_truncates_stderr_in_error(monkeypatch, tmp_path):
    from fast_domain.assets.services import asset_verification_service

    monkeypatch.setattr(
        asset_verification_service, "_FFPROBE_STDERR_MAX_BYTES", 32
    )
    file_path = tmp_path / "media.mp4"
    file_path.write_bytes(b"media")
    process = FakeFFprobeProcess(
        stderr=b"ffprobe failed: " + b"x" * 100,
        returncode=1,
    )

    with patch.object(
        asset_verification_service.subprocess,
        "Popen",
        return_value=process,
    ):
        with pytest.raises(ValidationError) as error:
            AssetVerificationService(session=MagicMock())._run_ffprobe(file_path)

    assert len(str(error.value)) <= 32
    assert str(error.value).startswith("ffprobe failed:")


def test_run_ffprobe_strips_file_path_from_stderr(monkeypatch, tmp_path):
    from fast_domain.assets.services import asset_verification_service

    file_path = tmp_path / "media.mp4"
    file_path.write_bytes(b"media")
    process = FakeFFprobeProcess(
        stderr=f"Invalid data in file {file_path}\nsecond diagnostic".encode(),
        returncode=1,
    )

    with patch.object(
        asset_verification_service.subprocess,
        "Popen",
        return_value=process,
    ):
        with pytest.raises(ValidationError) as error:
            AssetVerificationService(session=MagicMock())._run_ffprobe(file_path)

    assert str(file_path) not in str(error.value)
    assert "[stored file]" in str(error.value)
    assert len(str(error.value)) <= 256


def test_verify_asset_persists_only_exception_class_in_error(monkeypatch):
    asset = SimpleNamespace(
        id=1,
        type=AssetType.AUDIO,
        storage_path="assets/general/audio.mp3",
        audio=SimpleNamespace(duration_ms=100),
        verification_status=AssetVerificationStatus.PENDING,
        verification_attempted_at=None,
        verification_retry_count=0,
        verification_error="",
    )
    asset_repo = MagicMock()
    asset_repo.get_by_id.return_value = asset
    session = MagicMock()
    service = AssetVerificationService(session=session, asset_repo=asset_repo)

    def fail_verification(_asset):
        raise ValidationError("Stored file not found: C:/private/audio.mp3")

    monkeypatch.setattr(service, "_verify_metadata", fail_verification)

    result = service.verify_asset(1)

    assert result.error == "ValidationError"
    assert asset.verification_error == "ValidationError"
    log = session.add.call_args.args[0]
    assert log.message == "ValidationError"
    assert "private" not in result.error


def test_run_ffprobe_kills_process_on_timeout(monkeypatch, tmp_path):
    from fast_domain.assets.services import asset_verification_service

    monkeypatch.setattr(asset_verification_service, "_FFPROBE_TIMEOUT_SECONDS", 0)
    file_path = tmp_path / "media.mp4"
    file_path.write_bytes(b"media")
    process = FakeFFprobeProcess(wait_until_killed=True)

    with patch.object(
        asset_verification_service.subprocess,
        "Popen",
        return_value=process,
    ):
        with pytest.raises(ValidationError, match="ffprobe timed out"):
            AssetVerificationService(session=MagicMock())._run_ffprobe(file_path)

    assert process.killed is True
