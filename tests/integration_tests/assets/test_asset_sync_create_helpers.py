from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVerificationStatus,
)
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.services.asset_create_service import AssetCreateService
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.services.asset_verification_dispatcher import (
    AssetVerificationDispatcher,
)
from fast_domain.exceptions import (
    DuplicateResourceError,
    InvalidFileExtensionError,
    InvalidMimeTypeError,
    ValidationError,
)

MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00audio data"
AUDIO_SAMPLES = [
    ("sample.mp3", "audio/mpeg", MP3_BYTES),
    ("sample.wav", "audio/wav", b"RIFF\x00\x00\x00\x00WAVEfmt "),
    ("sample.ogg", "audio/ogg", b"OggS audio data"),
]


def _youtube_metadata(video_id: str, *, title: str = "Video") -> dict[str, object]:
    return {
        "video_id": video_id,
        "youtube_url": f"https://www.youtube.com/watch?v={video_id}",
        "title": title,
        "channel_name": "Channel",
        "duration_ms": 1200,
        "thumbnail_url": f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg",
    }


def _add_youtube_asset(db_test, video_id: str, *, deleted: bool = False) -> AssetItemModel:
    asset = AssetItemModel(
        title="Existing Video",
        type=AssetType.YOUTUBE,
        identity_type="video_id",
        identity_key=video_id,
        meta={},
        storage_path="",
        size_bytes=0,
        note="",
        verification_status=AssetVerificationStatus.NOT_REQUIRED,
        source="first-domain",
        deleted_at=datetime.now(timezone.utc) if deleted else None,
    )
    asset.youtube = AssetItemYoutubeModel(
        video_id=video_id,
        youtube_url=f"https://www.youtube.com/watch?v={video_id}",
        channel_name="Channel",
        duration_ms=1000,
        thumbnail_url="",
    )
    db_test.add(asset)
    db_test.flush()
    return asset


def test_get_or_create_youtube_asset_sync_reuses_existing(db_test):
    existing = _add_youtube_asset(db_test, "dQw4w9WgXcQ")

    asset, created = AssetCreateService().get_or_create_youtube_asset_sync(
        db_test,
        metadata=_youtube_metadata("dQw4w9WgXcQ"),
        source=" second-domain ",
    )

    assert asset.id == existing.id
    assert asset.source == "first-domain"
    assert created is False


def test_get_or_create_youtube_asset_sync_creates_and_flushes_once(db_test, monkeypatch):
    service = AssetCreateService()
    flush = db_test.flush
    flush_calls = 0

    def count_flush(*args, **kwargs):
        nonlocal flush_calls
        flush_calls += 1
        return flush(*args, **kwargs)

    monkeypatch.setattr(db_test, "flush", count_flush)
    asset, created = service.get_or_create_youtube_asset_sync(
        db_test,
        metadata=_youtube_metadata("dQw4w9WgXcQ", title="New Video"),
        source=" domain ",
        note="note",
        meta_extra={"kind": "test"},
    )

    assert created is True
    assert asset.id is not None
    assert asset.title == "New Video"
    assert asset.source == "domain"
    assert asset.youtube.video_id == "dQw4w9WgXcQ"
    assert flush_calls == 1


@pytest.mark.parametrize(
    ("metadata", "video_id", "source"),
    [
        ({}, None, "domain"),
        (_youtube_metadata("dQw4w9WgXcQ"), "Tvx-jhw2WJY", "domain"),
        (_youtube_metadata("dQw4w9WgXcQ"), None, " "),
    ],
)
def test_get_or_create_youtube_asset_sync_validates_metadata_and_source(
    db_test, metadata, video_id, source
):
    with pytest.raises(ValidationError):
        AssetCreateService().get_or_create_youtube_asset_sync(
            db_test,
            metadata=metadata,
            video_id=video_id,
            source=source,
        )


def test_get_or_create_youtube_assets_deduplicates_and_flushes_once(db_test, monkeypatch):
    service = AssetCreateService()
    flush = db_test.flush
    flush_calls = 0
    find_existing = AssetIdentityService.find_existing_assets
    identity_batches = []

    def count_flush(*args, **kwargs):
        nonlocal flush_calls
        flush_calls += 1
        return flush(*args, **kwargs)

    def count_lookup(session, identities, **kwargs):
        identity_pairs = tuple(identities)
        identity_batches.append((identity_pairs, kwargs))
        return find_existing(session, identity_pairs, **kwargs)

    monkeypatch.setattr(db_test, "flush", count_flush)
    monkeypatch.setattr(
        AssetIdentityService, "find_existing_assets", staticmethod(count_lookup)
    )
    outcomes = service.get_or_create_youtube_assets(
        db_test,
        [
            {"metadata": _youtube_metadata("dQw4w9WgXcQ", title="First"), "source": "first"},
            {"metadata": _youtube_metadata("dQw4w9WgXcQ", title="Second"), "source": "second"},
        ],
    )

    assert outcomes[0][0] is outcomes[1][0]
    assert [created for _, created in outcomes] == [True, False]
    assert outcomes[0][0].title == "First"
    assert identity_batches == [
        ((("video_id", "dQw4w9WgXcQ"),), {"type": AssetType.YOUTUBE})
    ]
    assert flush_calls == 1


@pytest.mark.parametrize("video_count", [1, 4])
def test_get_or_create_youtube_assets_uses_constant_selects_for_new_videos(
    db_test, statement_counter, video_count
):
    video_ids = [
        "dQw4w9WgXcQ",
        "Tvx-jhw2WJY",
        "O2GjL17o2V8",
        "ZbZSe6N_BXs",
    ][:video_count]
    items = [
        {"metadata": _youtube_metadata(video_id), "source": "batch-test"}
        for video_id in video_ids
    ]

    with statement_counter(db_test.get_bind()) as counter:
        outcomes = AssetCreateService().get_or_create_youtube_assets(db_test, items)

    assert len(outcomes) == video_count
    assert [created for _, created in outcomes] == [True] * video_count
    assert counter.select_count == 1


def test_get_or_create_youtube_assets_handles_existing_deleted_and_new_videos(db_test):
    existing = _add_youtube_asset(db_test, "dQw4w9WgXcQ")
    deleted = _add_youtube_asset(db_test, "Tvx-jhw2WJY", deleted=True)

    outcomes = AssetCreateService().get_or_create_youtube_assets(
        db_test,
        [
            {"metadata": _youtube_metadata("dQw4w9WgXcQ"), "source": "second"},
            {"metadata": _youtube_metadata("Tvx-jhw2WJY"), "source": "new-domain"},
            {"metadata": _youtube_metadata("O2GjL17o2V8"), "source": "new-domain"},
        ],
    )

    assert outcomes[0] == (existing, False)
    assert outcomes[1][0].id != deleted.id
    assert outcomes[1][0].deleted_at is None
    assert outcomes[1][1] is True
    assert outcomes[2][0].youtube.video_id == "O2GjL17o2V8"
    assert outcomes[2][1] is True


def test_find_existing_assets_groups_queries_and_selects_lowest_live_id(
    db_test, statement_counter
):
    def add_identity(identity_type, identity_key, *, deleted=False):
        asset = AssetItemModel(
            title="Identity Test",
            type=AssetType.AUDIO,
            identity_type=identity_type,
            identity_key=identity_key,
            meta={},
            storage_path="",
            size_bytes=0,
            note="",
            verification_status=AssetVerificationStatus.NOT_REQUIRED,
            source="test",
            deleted_at=datetime.now(timezone.utc) if deleted else None,
        )
        db_test.add(asset)
        db_test.flush()
        return asset

    first_duplicate = add_identity("batch_test", "duplicate")
    add_identity("batch_test", "duplicate")
    other_type = add_identity("other_test", "other")
    add_identity("batch_test", "deleted", deleted=True)

    with statement_counter(db_test.get_bind()) as counter:
        existing = AssetIdentityService.find_existing_assets(
            db_test,
            [
                ("batch_test", "duplicate"),
                ("batch_test", "deleted"),
                ("other_test", "other"),
            ],
        )

    assert existing == {
        ("batch_test", "duplicate"): first_duplicate,
        ("other_test", "other"): other_type,
    }
    assert counter.asset_item_select_count == 2

    with statement_counter(db_test.get_bind()) as counter:
        empty_result = AssetIdentityService.find_existing_assets(db_test, [])

    assert empty_result == {}
    assert counter.count == 0


def test_get_or_create_youtube_assets_reuses_existing_and_creates_new(db_test):
    existing = _add_youtube_asset(db_test, "dQw4w9WgXcQ")

    outcomes = AssetCreateService().get_or_create_youtube_assets(
        db_test,
        [
            {"metadata": _youtube_metadata("dQw4w9WgXcQ"), "source": "second"},
            {"metadata": _youtube_metadata("Tvx-jhw2WJY"), "source": "new-domain"},
        ],
    )

    assert outcomes[0] == (existing, False)
    assert outcomes[1][0].youtube.video_id == "Tvx-jhw2WJY"
    assert outcomes[1][1] is True


def test_get_or_create_youtube_assets_creates_for_soft_deleted_duplicate(db_test):
    deleted = _add_youtube_asset(db_test, "dQw4w9WgXcQ", deleted=True)

    asset, created = AssetCreateService().get_or_create_youtube_assets(
        db_test,
        [{"metadata": _youtube_metadata("dQw4w9WgXcQ"), "source": "new-domain"}],
    )[0]

    assert asset.id != deleted.id
    assert asset.deleted_at is None
    assert created is True


@pytest.mark.parametrize(("filename", "content_type", "content"), AUDIO_SAMPLES)
def test_create_audio_asset_from_bytes_writes_pending_asset_and_dispatches(
    db_test, configure_upload_dirs, filename, content_type, content
):
    dispatcher = Mock()

    asset = AssetCreateService().create_audio_asset_from_bytes(
        db_test,
        content=content,
        filename=filename,
        content_type=content_type,
        source=" domain ",
        group="songs",
        duration_ms=1234,
        metadata={"language": "en"},
        dispatcher=dispatcher,
    )

    assert asset.id is not None
    assert asset.type == AssetType.AUDIO
    assert asset.identity_type == "content_hash"
    assert asset.verification_status == AssetVerificationStatus.PENDING
    assert asset.source == "domain"
    assert asset.storage_path.startswith("assets/songs/")
    assert (configure_upload_dirs / asset.storage_path).read_bytes() == content
    assert asset.audio.duration_ms == 1234
    dispatcher.assert_called_once_with(asset)


def test_create_audio_asset_from_bytes_rejects_duplicate_identity(
    db_test, configure_upload_dirs
):
    service = AssetCreateService()
    service.create_audio_asset_from_bytes(
        db_test,
        content=MP3_BYTES,
        filename="sample.mp3",
        content_type="audio/mpeg",
        source="domain",
    )

    with pytest.raises(DuplicateResourceError):
        service.create_audio_asset_from_bytes(
            db_test,
            content=MP3_BYTES,
            filename="copy.mp3",
            content_type="audio/mpeg",
            source="domain",
        )


@pytest.mark.parametrize(
    ("filename", "content_type", "content", "error"),
    [
        ("sample.txt", "audio/mpeg", MP3_BYTES, InvalidFileExtensionError),
        ("sample.mp3", "audio/wav", MP3_BYTES, InvalidMimeTypeError),
        ("sample.mp3", "audio/aac", MP3_BYTES, InvalidMimeTypeError),
        ("sample.mp3", "audio/mpeg", b"not audio", InvalidMimeTypeError),
    ],
)
def test_create_audio_asset_from_bytes_rejects_invalid_upload(
    db_test, filename, content_type, content, error
):
    with pytest.raises(error):
        AssetCreateService().create_audio_asset_from_bytes(
            db_test,
            content=content,
            filename=filename,
            content_type=content_type,
            source="domain",
        )


def test_create_audio_asset_from_bytes_failed_flush_removes_file_and_keeps_session_usable(
    db_test, configure_upload_dirs, monkeypatch
):
    service = AssetCreateService()
    original_flush = db_test.flush

    def failing_flush(*args, **kwargs):
        raise RuntimeError("flush failed")

    monkeypatch.setattr(db_test, "flush", failing_flush)
    with pytest.raises(RuntimeError, match="flush failed"):
        service.create_audio_asset_from_bytes(
            db_test,
            content=MP3_BYTES,
            filename="sample.mp3",
            content_type="audio/mpeg",
            source="domain",
        )
    monkeypatch.setattr(db_test, "flush", original_flush)

    assert list(configure_upload_dirs.rglob("*.mp3")) == []
    assert db_test.query(AssetItemModel).count() == 0
    recovered = service.create_audio_asset_from_bytes(
        db_test,
        content=MP3_BYTES,
        filename="sample.mp3",
        content_type="audio/mpeg",
        source="domain",
    )
    assert recovered.id is not None


def test_create_audio_asset_from_bytes_only_dispatches_when_given(
    db_test, configure_upload_dirs, monkeypatch
):
    default_dispatcher = Mock()
    monkeypatch.setattr(
        AssetVerificationDispatcher, "enqueue_after_create", default_dispatcher
    )

    asset = AssetCreateService().create_audio_asset_from_bytes(
        db_test,
        content=MP3_BYTES,
        filename="sample.mp3",
        content_type="audio/mpeg",
        source="domain",
    )

    assert asset.verification_status == AssetVerificationStatus.PENDING
    default_dispatcher.assert_not_called()
