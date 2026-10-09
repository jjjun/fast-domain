from unittest.mock import Mock

from fast_domain.assets.services.asset_purge_service import AssetPurgeService
from tests.fixtures.filesystem import stub_locked_unlink


def test_delete_single_file_refuses_paths_outside_upload_root(tmp_path):
    upload_root = tmp_path / "uploads"
    upload_root.mkdir()
    outside_file = tmp_path / "outside.txt"
    outside_file.write_bytes(b"keep")

    service = AssetPurgeService(Mock(), retention_days=3, upload_root=upload_root)

    assert service._delete_single_file(str(outside_file)) is False
    assert service._delete_single_file("../outside.txt") is False
    assert outside_file.exists() is True


def test_delete_single_file_retries_transient_file_lock(tmp_path, monkeypatch):
    upload_root = tmp_path / "uploads"
    file_path = upload_root / "assets" / "youtube" / "locked.mp4"
    file_path.parent.mkdir(parents=True)
    file_path.write_bytes(b"video")
    attempts = stub_locked_unlink(
        monkeypatch,
        file_path,
        failures=2,
        message="file is temporarily locked",
    )
    session = Mock()
    query = Mock()
    query.filter.return_value.first.return_value = None
    query.join.return_value.filter.return_value.first.return_value = None
    session.query.return_value = query
    service = AssetPurgeService(
        session,
        retention_days=3,
        upload_root=upload_root,
        file_delete_retry_delay_seconds=0,
    )

    assert service._delete_single_file("assets/youtube/locked.mp4") is True
    assert len(attempts) == 2
    assert file_path.exists() is False
