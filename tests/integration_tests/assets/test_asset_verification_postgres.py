"""PostgreSQL coverage for per-asset failure isolation in asset verification.

SQLite does not enforce the 32-bit INTEGER range, so the overflow and the
failed-transaction behavior only show up on PostgreSQL.
"""

import os
import uuid

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import selectinload, sessionmaker

from fast_domain.assets.models import (
    AssetItemAudioModel,
    AssetItemImageModel,
    AssetItemJobLogModel,
    AssetItemLinkModel,
    AssetItemModel,
    AssetItemTagLinkModel,
    AssetItemTagModel,
    AssetItemVerificationLogModel,
    AssetItemVideoModel,
    AssetItemYoutubeModel,
    AssetType,
    AssetVerificationStatus,
)
from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationService,
)
from tests.fixtures.assets import make_test_asset_item

POSTGRES_URL = os.getenv("FAST_DOMAIN_TEST_POSTGRES_URL")
pytestmark = [
    pytest.mark.allow_network,
    pytest.mark.skipif(
        not POSTGRES_URL,
        reason="FAST_DOMAIN_TEST_POSTGRES_URL is required for PostgreSQL integration coverage",
    ),
]

INT32_OVERFLOW = 2**31
CLIENT_DURATION_MS = 2500


@pytest.fixture
def postgres_schema():
    schema = "asset_verification_" + uuid.uuid4().hex
    admin = create_engine(POSTGRES_URL, connect_args={"connect_timeout": 5})
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        POSTGRES_URL,
        connect_args={
            "connect_timeout": 5,
            "options": f"-csearch_path={schema} -clock_timeout=5000 -cstatement_timeout=10000",
        },
    )
    # verify_asset loads every detail table through detail_load_options().
    AssetItemModel.metadata.create_all(
        engine,
        tables=[
            model.__table__
            for model in (
                AssetItemModel,
                AssetItemAudioModel,
                AssetItemImageModel,
                AssetItemVideoModel,
                AssetItemYoutubeModel,
                AssetItemLinkModel,
                AssetItemTagModel,
                AssetItemTagLinkModel,
                AssetItemJobLogModel,
                AssetItemVerificationLogModel,
            )
        ],
    )
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def uploads_root(monkeypatch, tmp_path):
    from fast_domain.config import config

    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(config.files, "upload_path", str(root))
    monkeypatch.setattr(config.assets, "video_metadata_verifier", None)
    return root


def _add_pending_audio_assets(factory, names):
    ids = []
    with factory.begin() as session:
        for name in names:
            asset = make_test_asset_item(
                title=name,
                type=AssetType.AUDIO,
                storage_path=f"assets/general/{name}.mp3",
                size_bytes=10,
                note="",
                verification_status=AssetVerificationStatus.PENDING,
            )
            asset.audio = AssetItemAudioModel(duration_ms=CLIENT_DURATION_MS)
            session.add(asset)
            session.flush()
            ids.append(asset.id)
    return ids


def _run_batch(factory):
    # repom sessions run with autoflush=False.
    with factory.begin() as session:
        return AssetVerificationService(session).verify_assets(limit=10, mode="new")


def _reload(factory):
    with factory() as session:
        assets = session.scalars(
            select(AssetItemModel)
            .options(selectinload(AssetItemModel.audio))
            .order_by(AssetItemModel.id)
        ).all()
        logs = session.scalars(
            select(AssetItemVerificationLogModel).order_by(
                AssetItemVerificationLogModel.asset_item_id
            )
        ).all()
        session.expunge_all()
    return assets, logs


def test_database_error_on_one_asset_does_not_abort_batch(
    monkeypatch, postgres_schema, uploads_root
):
    from fast_domain.config import config

    def audio_verifier(path):
        # A downstream verifier is not bound by the ffprobe range checks.
        if path.name == "first.mp3":
            return {"duration_ms": INT32_OVERFLOW}
        return {"duration_ms": CLIENT_DURATION_MS}

    monkeypatch.setattr(config.assets, "audio_metadata_verifier", audio_verifier)
    factory = sessionmaker(bind=postgres_schema, autoflush=False)
    first_id, second_id, third_id = _add_pending_audio_assets(
        factory, ["first", "second", "third"]
    )

    results = _run_batch(factory)

    assert [(r.asset_id, r.status) for r in results] == [
        (first_id, "verification_failed"),
        (second_id, "verified"),
        (third_id, "verified"),
    ]
    assert results[0].error == "DataError"
    assets, logs = _reload(factory)
    first, second, third = assets
    assert first.verification_status is AssetVerificationStatus.VERIFICATION_FAILED
    assert first.verification_error == "DataError"
    assert first.verification_retry_count == 1
    assert first.verification_attempted_at is not None
    assert first.audio.duration_ms == CLIENT_DURATION_MS
    for verified in (second, third):
        assert verified.verification_status is AssetVerificationStatus.VERIFIED
        assert verified.verified_at is not None
    assert [(log.asset_item_id, log.status) for log in logs] == [
        (first_id, "verification_failed"),
        (second_id, "verified"),
        (third_id, "verified"),
    ]


def test_oversized_ffprobe_duration_fails_only_that_asset(
    monkeypatch, postgres_schema, uploads_root
):
    def run_ffprobe(self, file_path):
        seconds = "1000000000" if file_path.name == "first.mp3" else "2.5"
        return {"format": {"duration": seconds}}

    monkeypatch.setattr(AssetVerificationService, "_run_ffprobe", run_ffprobe)
    factory = sessionmaker(bind=postgres_schema, autoflush=False)
    first_id, second_id, third_id = _add_pending_audio_assets(
        factory, ["first", "second", "third"]
    )

    results = _run_batch(factory)

    assert [(r.asset_id, r.status) for r in results] == [
        (first_id, "verification_failed"),
        (second_id, "verified"),
        (third_id, "verified"),
    ]
    assert results[0].error == "ValidationError"
    assets, _logs = _reload(factory)
    first, second, third = assets
    assert first.verification_status is AssetVerificationStatus.VERIFICATION_FAILED
    assert first.audio.duration_ms == CLIENT_DURATION_MS
    assert second.verification_status is AssetVerificationStatus.VERIFIED
    assert third.verification_status is AssetVerificationStatus.VERIFIED
    assert not any(
        asset.verification_status is AssetVerificationStatus.PENDING for asset in assets
    )
