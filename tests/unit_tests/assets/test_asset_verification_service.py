from __future__ import annotations

import io
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.exc import DataError

from fast_domain.assets.models.asset_item import AssetType, AssetVerificationStatus
from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationResult,
    AssetVerificationService,
    _require_int32_range,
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


def _verifiable_asset(asset_type):
    if asset_type == AssetType.AUDIO:
        detail = SimpleNamespace(duration_ms=100)
    else:
        detail = SimpleNamespace(width=640, height=480, fps=30, duration_ms=100, codec="h264")
    return SimpleNamespace(
        id=1,
        type=asset_type,
        storage_path="assets/general/media.bin",
        verification_status=AssetVerificationStatus.PENDING,
        verification_attempted_at=None,
        verification_retry_count=0,
        verification_error="",
        **{asset_type.value: detail},
    )


def _ffprobe_service(monkeypatch, asset, payload, session=None):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "audio_metadata_verifier", None)
    monkeypatch.setattr(config.assets, "video_metadata_verifier", None)
    asset_repo = MagicMock()
    asset_repo.get_by_id.return_value = asset
    service = AssetVerificationService(
        session=session or MagicMock(), asset_repo=asset_repo
    )
    monkeypatch.setattr(
        service, "_resolve_storage_path", lambda storage_path: Path(storage_path)
    )
    monkeypatch.setattr(service, "_run_ffprobe", lambda file_path: payload)
    return service


def _video_payload(*, duration="1", width=1920, height=1080, frame_rate="30/1"):
    return {
        "format": {"duration": duration},
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": width,
                "height": height,
                "avg_frame_rate": frame_rate,
            }
        ],
    }


def _assert_rejected_without_orm_write(service, asset, detail_before):
    result = service.verify_asset(1)

    assert result.status == AssetVerificationStatus.VERIFICATION_FAILED.value
    assert result.error == "ValidationError"
    assert result.verified_metadata == {}
    assert asset.verification_status == AssetVerificationStatus.VERIFICATION_FAILED
    assert asset.verification_error == "ValidationError"
    assert asset.verification_retry_count == 1
    detail = getattr(asset, asset.type.value)
    assert vars(detail) == detail_before
    service.session.begin_nested.assert_not_called()
    log = service.session.add.call_args.args[0]
    assert log.status == AssetVerificationStatus.VERIFICATION_FAILED.value
    assert log.message == "ValidationError"
    assert log.verified_metadata == {}


@pytest.mark.parametrize("duration", ["1000000000", "2147484", "nan", "inf", "-inf", "-1"])
def test_verify_asset_rejects_out_of_range_audio_duration(monkeypatch, duration):
    asset = _verifiable_asset(AssetType.AUDIO)
    service = _ffprobe_service(monkeypatch, asset, {"format": {"duration": duration}})

    _assert_rejected_without_orm_write(service, asset, {"duration_ms": 100})


@pytest.mark.parametrize(
    "overrides",
    [
        {"duration": "1000000000"},
        {"duration": "2147484"},
        {"duration": "nan"},
        {"duration": "inf"},
        {"duration": "-inf"},
        {"duration": "-1"},
        {"width": 2**31},
        {"width": -1},
        {"height": 2**31},
        {"height": -1},
        {"frame_rate": "2147483648/1"},
        {"frame_rate": "-30/1"},
        {"frame_rate": "nan"},
        {"frame_rate": "inf"},
    ],
    ids=lambda overrides: "-".join(f"{key}={value}" for key, value in overrides.items()),
)
def test_verify_asset_rejects_out_of_range_video_values(monkeypatch, overrides):
    asset = _verifiable_asset(AssetType.VIDEO)
    service = _ffprobe_service(monkeypatch, asset, _video_payload(**overrides))

    _assert_rejected_without_orm_write(
        service,
        asset,
        {"width": 640, "height": 480, "fps": 30, "duration_ms": 100, "codec": "h264"},
    )


def test_ffprobe_verifiers_accept_values_inside_the_column_range(monkeypatch):
    service = AssetVerificationService(session=MagicMock())
    monkeypatch.setattr(
        service,
        "_run_ffprobe",
        lambda file_path: _video_payload(duration="2147483", frame_rate="30000/1001"),
    )

    assert service._verify_video_with_ffprobe(Path("media.mp4")) == {
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "duration_ms": 2147483000,
        "codec": "h264",
    }
    monkeypatch.setattr(
        service, "_run_ffprobe", lambda file_path: {"format": {"duration": "1.5"}}
    )
    assert service._verify_audio_with_ffprobe(Path("media.mp3")) == {"duration_ms": 1500}


@pytest.mark.parametrize("value", [0, 1, 2**31 - 1])
def test_require_int32_range_accepts_column_bounds(value):
    assert _require_int32_range("duration_ms", value) == value


@pytest.mark.parametrize("value", [-1, 2**31, 1e12, float("nan"), float("inf"), float("-inf")])
def test_require_int32_range_rejects_values_outside_the_column(value):
    with pytest.raises(ValidationError, match="duration_ms is out of range"):
        _require_int32_range("duration_ms", value)


def test_verify_asset_records_failure_after_persistence_error_in_savepoint(monkeypatch):
    asset = _verifiable_asset(AssetType.AUDIO)
    session = MagicMock()
    session.flush.side_effect = [DataError("INSERT", {}, Exception("integer out of range")), None]
    service = _ffprobe_service(
        monkeypatch, asset, {"format": {"duration": "2.5"}}, session=session
    )

    result = service.verify_asset(1)

    session.begin_nested.assert_called_once_with()
    assert session.flush.call_count == 2
    assert result.status == AssetVerificationStatus.VERIFICATION_FAILED.value
    assert result.error == "DataError"
    assert asset.verification_status == AssetVerificationStatus.VERIFICATION_FAILED
    assert asset.verification_retry_count == 1
    log = session.add.call_args.args[0]
    assert log.status == AssetVerificationStatus.VERIFICATION_FAILED.value
    assert log.message == "DataError"
