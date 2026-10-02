from pathlib import Path

import pytest

from fast_domain.assets.services.file_delete import unlink_with_retry
from tests.fixtures.filesystem import stub_locked_unlink


def test_unlink_with_retry_retries_transient_oserror(tmp_path, monkeypatch):
    file_path = tmp_path / "locked.mp4"
    file_path.write_bytes(b"video")
    attempts = stub_locked_unlink(
        monkeypatch, file_path, failures=2, message="temporarily locked"
    )
    sleeps: list[float] = []

    monkeypatch.setattr(
        "fast_domain.assets.services.file_delete.time.sleep",
        lambda delay: sleeps.append(delay),
    )

    assert unlink_with_retry(file_path, attempts=3, delay_seconds=0.1) is True
    assert len(attempts) == 2
    assert sleeps == [0.1, 0.1]
    assert file_path.exists() is False


def test_unlink_with_retry_raises_after_attempts_exhausted(tmp_path, monkeypatch):
    file_path = tmp_path / "locked.mp4"
    file_path.write_bytes(b"video")

    attempts = stub_locked_unlink(
        monkeypatch, file_path, failures=None, message="locked"
    )
    monkeypatch.setattr(
        "fast_domain.assets.services.file_delete.time.sleep",
        lambda delay: None,
    )

    with pytest.raises(PermissionError):
        unlink_with_retry(file_path, attempts=3, delay_seconds=0.1)

    assert file_path.exists() is True
    assert len(attempts) == 3


def test_unlink_with_retry_treats_missing_file_as_idempotent_success(
    tmp_path,
    monkeypatch,
):
    file_path = tmp_path / "already-gone.mp4"

    def missing_unlink(self, *args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(Path, "unlink", missing_unlink)

    assert unlink_with_retry(file_path, attempts=3, delay_seconds=0) is False
