from pathlib import Path

import pytest

from fast_domain.assets.services.file_delete import unlink_with_retry


def test_unlink_with_retry_retries_transient_oserror(tmp_path, monkeypatch):
    file_path = tmp_path / "locked.mp4"
    file_path.write_bytes(b"video")
    original_unlink = Path.unlink
    attempts = {"count": 0}
    sleeps: list[float] = []

    def flaky_unlink(self, *args, **kwargs):
        if self == file_path and attempts["count"] < 2:
            attempts["count"] += 1
            raise PermissionError("temporarily locked")
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", flaky_unlink)
    monkeypatch.setattr(
        "fast_domain.assets.services.file_delete.time.sleep",
        lambda delay: sleeps.append(delay),
    )

    assert unlink_with_retry(file_path, attempts=3, delay_seconds=0.1) is True
    assert attempts["count"] == 2
    assert sleeps == [0.1, 0.1]
    assert file_path.exists() is False


def test_unlink_with_retry_raises_after_attempts_exhausted(tmp_path, monkeypatch):
    file_path = tmp_path / "locked.mp4"
    file_path.write_bytes(b"video")

    def locked_unlink(self, *args, **kwargs):
        raise PermissionError("locked")

    monkeypatch.setattr(Path, "unlink", locked_unlink)
    monkeypatch.setattr(
        "fast_domain.assets.services.file_delete.time.sleep",
        lambda delay: None,
    )

    with pytest.raises(PermissionError):
        unlink_with_retry(file_path, attempts=3, delay_seconds=0.1)

    assert file_path.exists() is True


def test_unlink_with_retry_treats_missing_file_as_idempotent_success(
    tmp_path,
    monkeypatch,
):
    file_path = tmp_path / "already-gone.mp4"

    def missing_unlink(self, *args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(Path, "unlink", missing_unlink)

    assert unlink_with_retry(file_path, attempts=3, delay_seconds=0) is False
