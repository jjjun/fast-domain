from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def _build_admin_user():
    from fast_domain.auth.models import User

    return User(
        id=1,
        email="admin@example.com",
        hashed_password="hashed",
        role="admin",
        display_name="Admin User",
        is_active=True,
        is_verified=True,
        is_superuser=False,
    )


@pytest.fixture(autouse=True)
def enable_assets_feature():
    from fast_domain.config import config

    original_enable = config.assets.enable
    original_soft_delete_cleanup = config.assets.soft_delete_relation_cleanup
    original_purge_cleanup = config.assets.purge_relation_cleanup
    original_audio_verifier = config.assets.audio_metadata_verifier
    original_video_verifier = config.assets.video_metadata_verifier
    original_stale_after = config.assets.verification_stale_after_hours
    config.assets.enable = True
    config.assets.soft_delete_relation_cleanup = None
    config.assets.purge_relation_cleanup = None
    config.assets.audio_metadata_verifier = None
    config.assets.video_metadata_verifier = None
    config.assets.verification_stale_after_hours = 24 * 30
    try:
        yield
    finally:
        config.assets.enable = original_enable
        config.assets.soft_delete_relation_cleanup = original_soft_delete_cleanup
        config.assets.purge_relation_cleanup = original_purge_cleanup
        config.assets.audio_metadata_verifier = original_audio_verifier
        config.assets.video_metadata_verifier = original_video_verifier
        config.assets.verification_stale_after_hours = original_stale_after


@pytest.fixture
def assets_api_client(db_test, async_db_test) -> TestClient:
    from fast_domain import create_app
    from fast_domain.assets.api.asset_routes import router as assets_router
    from fast_domain.auth.dependencies import get_current_active_user
    from fast_domain.testing import create_test_client
    from repom.database import get_async_db_session

    app = create_app(routers=[assets_router])
    client = create_test_client(app, db_test)

    async def override_get_async_db_session():
        yield async_db_test

    async def override_get_current_active_user():
        return _build_admin_user()

    app.dependency_overrides[get_async_db_session] = override_get_async_db_session
    app.dependency_overrides[get_current_active_user] = override_get_current_active_user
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
    monkeypatch.setattr(config.files, "upload_general_path", None)
    monkeypatch.setattr(config.files, "upload_file_path", None)
    monkeypatch.setattr(config.files, "upload_asset_path", None)
    return uploads_root


@pytest.fixture
def stub_task_list(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    task_file = tmp_path / "task_list.json"
    task_file.write_text(
        json.dumps(
            [
                {
                    "task_name": "sample_task",
                    "module_path": "tests.sample_task",
                    "enabled_api_access": True,
                    "is_hidden": False,
                    "tags": ["cron"],
                    "description": "Sample task for API tests",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    try:
        import routes.task as task_module

        monkeypatch.setattr(task_module, "TASK_LIST_JSONFILE_PATH", str(task_file), raising=False)
    except ModuleNotFoundError:
        pass
