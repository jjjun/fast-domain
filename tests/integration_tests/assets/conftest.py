from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event


@pytest.fixture(autouse=True)
def enable_assets_feature(monkeypatch: pytest.MonkeyPatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "enable", True)
    monkeypatch.setattr(config.assets, "soft_delete_relation_cleanup", None)
    monkeypatch.setattr(config.assets, "purge_relation_cleanup", None)
    monkeypatch.setattr(config.assets, "audio_metadata_verifier", None)
    monkeypatch.setattr(config.assets, "video_metadata_verifier", None)
    monkeypatch.setattr(config.assets, "verification_stale_after_hours", 24 * 30)


@pytest.fixture(scope="session")
def assets_test_app():
    from fast_domain import create_app
    from fast_domain.assets.api import ROUTERS

    return create_app(routers=list(ROUTERS))


@pytest.fixture(scope="module")
def assets_auth_test_app():
    from fast_domain.assets.api import ROUTERS
    from fast_domain.config import config
    from tests.support.auth import build_auth_app

    original_enable = config.assets.enable
    config.assets.enable = True
    try:
        return build_auth_app(
            auth_config={"allow_user_registration": True},
            extra_routers=ROUTERS,
        )
    finally:
        config.assets.enable = original_enable


@pytest.fixture
def assets_auth_client(auth_client_factory, assets_auth_test_app) -> TestClient:
    return auth_client_factory(
        assets_auth_test_app,
        auth_config={"allow_user_registration": True},
    )


@pytest.fixture
def fake_session_context(db_test):
    @contextmanager
    def fake_session():
        yield db_test

    return fake_session


async def _get_youtube_records_by_asset_item_id(session, asset_item_id: int):
    from sqlalchemy import select

    from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel

    result = await session.execute(
        select(AssetItemYoutubeModel).where(
            AssetItemYoutubeModel.asset_item_id == asset_item_id
        )
    )
    return result.scalars().all()


@pytest.fixture
def youtube_records_by_asset_item_id():
    return _get_youtube_records_by_asset_item_id


@pytest.fixture
def statement_counter():
    @contextmanager
    def count_statements(engine):
        class Counter:
            def __init__(self) -> None:
                self.count = 0
                self.select_count = 0
                self.asset_item_select_count = 0

            def __call__(self, _connection, _cursor, statement, *_args) -> None:
                self.count += 1
                normalized_statement = statement.lstrip().upper()
                if normalized_statement.startswith("SELECT"):
                    self.select_count += 1
                    if "FROM ASSET_ITEMS" in normalized_statement:
                        self.asset_item_select_count += 1

        counter = Counter()
        event.listen(engine, "before_cursor_execute", counter)
        try:
            yield counter
        finally:
            event.remove(engine, "before_cursor_execute", counter)

    return count_statements


@pytest.fixture(scope="session")
def openapi_schema(assets_test_app):
    return assets_test_app.openapi()


@pytest.fixture
def assets_api_client(assets_test_app, db_test, async_db_test) -> TestClient:
    from repom.database import get_async_db_session

    from fast_domain.testing import create_test_client
    from tests.support.auth import install_admin_user_override

    app = assets_test_app
    client = create_test_client(app, db_test)

    async def override_get_async_db_session():
        yield async_db_test

    app.dependency_overrides[get_async_db_session] = override_get_async_db_session
    install_admin_user_override(app)
    try:
        yield client
    finally:
        if hasattr(app, "dependency_overrides"):
            app.dependency_overrides.clear()


@pytest.fixture
def configure_upload_dirs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    from fast_domain.config import config

    uploads_root = tmp_path / "uploads"
    monkeypatch.setattr(config.files, "upload_path", str(uploads_root))
    monkeypatch.setattr(config.files, "upload_file_path", None)
    monkeypatch.setattr(config.files, "upload_asset_path", None)
    return uploads_root


@pytest.fixture
def youtube_metadata_stub(monkeypatch: pytest.MonkeyPatch) -> dict:
    from unittest.mock import AsyncMock

    from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy

    mock_metadata = {
        "video_id": "dQw4w9WgXcQ",
        "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "channel_name": "Test Channel",
        "duration_ms": 212000,
        "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
    }
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )
    return mock_metadata


@pytest.fixture(autouse=True)
def link_metadata_stub(monkeypatch: pytest.MonkeyPatch) -> dict:
    from unittest.mock import AsyncMock

    from fast_domain.assets.strategies.link_strategy import LinkStrategy

    mock_metadata = {
        "title": "Test Link Title",
        "site_name": "Test Link Site",
        "description": "Test link metadata description",
    }
    monkeypatch.setattr(
        LinkStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )
    return mock_metadata
