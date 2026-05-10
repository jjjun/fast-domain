from contextlib import contextmanager

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from fast_domain.assets.models import (
    AssetItemAudioModel,
    AssetItemModel,
    AssetItemVerificationLogModel,
    AssetType,
)
from fast_domain.assets.tasks.assets.verification import _execute_verify_assets
from tests.fixtures.assets import make_test_asset_item

MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00audio data"


def test_create_audio_asset_starts_pending_verification(
    assets_api_client,
    configure_upload_dirs,
):
    response = assets_api_client.post(
        "/assets/audios",
        files={"file": ("sample.mp3", MP3_BYTES, "audio/mpeg")},
        data={"title": "Pending Audio", "duration_ms": 1234, "meta": "{}"},
    )

    assert response.status_code == 200
    item = response.json()["item"]
    assert item["verification_status"] == "pending"
    assert item["verified_at"] is None
    assert item["verification_error"] == ""


def test_execute_verify_assets_updates_audio_metadata_and_writes_audit_log(
    db_test,
    monkeypatch,
    tmp_path,
):
    from fast_domain.config import config

    uploads_root = tmp_path / "uploads"
    uploads_root.mkdir(parents=True, exist_ok=True)
    stored_file = uploads_root / "assets" / "general" / "sample.mp3"
    stored_file.parent.mkdir(parents=True, exist_ok=True)
    stored_file.write_bytes(b"fake audio")

    original_upload_path = config.files.upload_path
    original_audio_verifier = config.assets.audio_metadata_verifier

    @contextmanager
    def fake_transaction():
        yield db_test

    def fake_audio_verifier(path):
        assert path == stored_file
        return {"duration_ms": 2500}

    monkeypatch.setattr(
        "fast_domain.assets.tasks.assets.verification.get_reusable_sync_transaction",
        fake_transaction,
    )

    config.files.upload_path = str(uploads_root)
    config.assets.audio_metadata_verifier = fake_audio_verifier

    asset = make_test_asset_item(
        title="verify-audio",
        type=AssetType.AUDIO,
        storage_path="assets/general/sample.mp3",
        size_bytes=10,
        note="",
    )
    db_test.add(asset)
    db_test.flush()
    db_test.add(AssetItemAudioModel(asset_item_id=asset.id, duration_ms=1200))
    db_test.commit()

    try:
        result = _execute_verify_assets([asset.id], mode="all", source="test")
    finally:
        config.files.upload_path = original_upload_path
        config.assets.audio_metadata_verifier = original_audio_verifier

    assert result["verified_count"] == 1
    assert result["failed_count"] == 0
    refreshed_asset = db_test.execute(
        select(AssetItemModel)
        .options(selectinload(AssetItemModel.audio))
        .where(AssetItemModel.id == asset.id)
        .execution_options(populate_existing=True)
    ).scalar_one()
    assert refreshed_asset.verification_status.value == "mismatch"
    assert refreshed_asset.verified_at is not None
    assert refreshed_asset.verification_error == ""
    assert refreshed_asset.audio.duration_ms == 2500

    log = db_test.query(AssetItemVerificationLogModel).filter_by(asset_item_id=asset.id).one()
    assert log.status == "mismatch"
    assert log.source == "test"
    assert log.client_metadata == {"duration_ms": 1200}
    assert log.verified_metadata == {"duration_ms": 2500}
