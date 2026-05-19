from unittest.mock import AsyncMock

import pytest

from fast_domain.assets.models import AssetType
from fast_domain.assets.services.asset_verification_dispatcher import (
    AssetVerificationDispatcher,
)
from tests.fixtures.assets import make_test_asset_item

pytestmark = pytest.mark.anyio


async def test_enqueue_after_create_skips_when_arq_is_disabled(monkeypatch):
    from fast_domain.config import config

    asset = make_test_asset_item(
        id=1,
        title="audio",
        type=AssetType.AUDIO,
        storage_path="assets/general/sample.mp3",
        size_bytes=10,
        note="",
    )
    original_enable = config.arq.enable
    config.arq.enable = False
    try:
        assert await AssetVerificationDispatcher.enqueue_after_create(asset) is False
    finally:
        config.arq.enable = original_enable


async def test_enqueue_after_create_queues_job_when_arq_is_enabled(monkeypatch):
    from fast_domain.config import config

    asset = make_test_asset_item(
        id=7,
        title="video",
        type=AssetType.VIDEO,
        storage_path="assets/general/sample.mp4",
        size_bytes=10,
        note="",
    )
    mock_redis = AsyncMock()
    mock_redis.enqueue_job = AsyncMock()
    original_enable = config.arq.enable
    config.arq.enable = True
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_verification_dispatcher.get_redis_pool",
        AsyncMock(return_value=mock_redis),
        raising=False,
    )
    monkeypatch.setattr(
        "fast_domain.arq.get_redis_pool",
        AsyncMock(return_value=mock_redis),
    )

    try:
        assert await AssetVerificationDispatcher.enqueue_after_create(asset) is True
    finally:
        config.arq.enable = original_enable

    mock_redis.enqueue_job.assert_awaited_once_with("verify_asset_job", asset_id=7)
