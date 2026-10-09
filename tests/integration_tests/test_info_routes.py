from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVerificationStatus,
)
from fast_domain.invoke.models import TaskLog, TaskStatus

pytestmark = pytest.mark.usefixtures("clear_info_service_caches")


@pytest.fixture
def info_api_client(db_test, async_db_test) -> TestClient:
    from repom.database import get_async_db_session

    from fast_domain import create_app
    from fast_domain.info.api.routes import router as info_router
    from fast_domain.testing import create_test_client
    from tests.support.auth import install_admin_user_override

    app = create_app(routers=[info_router])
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


async def test_get_info_returns_runtime_information(
    info_api_client,
    async_db_test,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    from fast_domain.config import config

    uploads_root = tmp_path / "uploads"
    asset_root = uploads_root / "assets" / "general"
    asset_root.mkdir(parents=True)
    (asset_root / "sample.bin").write_bytes(b"x" * 300)

    original_assets_enable = config.assets.enable
    original_tasks_enable = config.tasks.enable
    original_upload_path = config.files.upload_path
    original_upload_file_path = config.files.upload_file_path
    original_upload_asset_path = config.files.upload_asset_path

    config.assets.enable = True
    config.tasks.enable = True
    monkeypatch.setattr(config.files, "upload_path", str(uploads_root))
    monkeypatch.setattr(config.files, "upload_file_path", None)
    monkeypatch.setattr(config.files, "upload_asset_path", None)

    async_db_test.add(
        AssetItemModel(
            title="Active Asset",
            type=AssetType.IMAGE,
            identity_type="content_hash",
            identity_key="active-key",
            meta={},
            storage_path="assets/general/active.bin",
            size_bytes=100,
            note="",
            verification_status=AssetVerificationStatus.NOT_REQUIRED,
            verification_error="",
        )
    )
    async_db_test.add(
        AssetItemModel(
            title="Deleted Asset",
            type=AssetType.AUDIO,
            identity_type="content_hash",
            identity_key="deleted-key",
            meta={},
            storage_path="assets/general/deleted.bin",
            size_bytes=50,
            note="",
            verification_status=AssetVerificationStatus.NOT_REQUIRED,
            verification_error="",
            deleted_at=datetime.now(timezone.utc),
        )
    )
    async_db_test.add(
        TaskLog(
            task_name="repom.backup",
            error_type="",
            message="ok",
            status=TaskStatus.success.value,
            pid=1234,
        )
    )
    async_db_test.add(
        TaskLog(
            task_name="tasks.cleanup-task-logs",
            error_type="",
            message="ok",
            status=TaskStatus.success.value,
            pid=1235,
        )
    )
    await async_db_test.commit()

    try:
        response = info_api_client.get("/info")
        assert response.status_code == 200

        data = response.json()
        assert data["response_cache_refresh_at"] is not None
        assert data["app"]["assets_enabled"] is True
        assert data["app"]["task_log_count"] == 2
        assert data["database"]["backend"] in {"sqlite", "postgres"}
        assert data["assets"]["enabled"] is True
        assert data["assets"]["filesystem_file_count"] == 1
        assert data["assets"]["filesystem_size_bytes"] == 300
        assert data["assets"]["filesystem_cache_refresh_at"] is not None
        assert all(
            "normalized_version" in tool
            for tool in data["assets"]["youtube_download"]["tools"]
        )
        assert "logical_total_size_bytes" not in data["assets"]
        assert "active_total_size_bytes" not in data["assets"]
        assert "deleted_total_size_bytes" not in data["assets"]
        assert "by_type" not in data["assets"]
    finally:
        config.assets.enable = original_assets_enable
        config.tasks.enable = original_tasks_enable
        config.files.upload_path = original_upload_path
        config.files.upload_file_path = original_upload_file_path
        config.files.upload_asset_path = original_upload_asset_path


async def test_get_info_can_skip_assets_filesystem_scan(
    info_api_client,
    async_db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    async_db_test.add(
        AssetItemModel(
            title="Logical Only Asset",
            type=AssetType.IMAGE,
            identity_type="content_hash",
            identity_key="logical-only",
            meta={},
            storage_path="assets/general/logical-only.bin",
            size_bytes=64,
            note="",
            verification_status=AssetVerificationStatus.NOT_REQUIRED,
            verification_error="",
        )
    )
    await async_db_test.commit()

    def _raise_if_called(_: str):
        raise AssertionError(
            "filesystem scan must be skipped when include_assets_fs=false"
        )

    monkeypatch.setattr(
        "fast_domain.info.service._collect_directory_stats", _raise_if_called
    )

    response = info_api_client.get("/info?include_assets_fs=false")
    assert response.status_code == 200

    data = response.json()
    assert data["response_cache_refresh_at"] is not None
    assert data["assets"]["filesystem_file_count"] == 0
    assert data["assets"]["filesystem_size_bytes"] == 0
    assert data["assets"]["filesystem_cache_refresh_at"] is None
    assert "logical_total_size_bytes" not in data["assets"]


async def test_get_info_accepts_include_database_size_query(info_api_client):
    response = info_api_client.get("/info?include_database_size=false")

    assert response.status_code == 200
    data = response.json()
    assert "database" in data


async def test_get_info_database_error_exposes_only_exception_class(
    info_api_client,
    async_db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "repom.config.config",
        SimpleNamespace(
            db_type="postgres",
            db_name="app_db",
            postgres_db="",
            db_url="postgresql+psycopg://user:pass@localhost:5432/app_db",
        ),
    )

    async def fail_execute(*_args, **_kwargs):
        raise OperationalError(
            "SELECT pg_database_size(current_database())",
            {},
            RuntimeError("connection to server at 10.0.0.5 failed"),
        )

    monkeypatch.setattr(async_db_test, "execute", fail_execute)

    response = info_api_client.get("/info?include_database_size=true")

    assert response.status_code == 200
    data = response.json()
    assert data["database"]["error"] == "OperationalError"
    assert "SELECT pg_database_size" not in response.text
    assert "10.0.0.5" not in response.text


def test_get_info_fds_returns_file_descriptor_breakdown(
    info_api_client,
    monkeypatch: pytest.MonkeyPatch,
):
    from fast_domain.info.api import routes
    from fast_domain.info.service import FileDescriptorInfo

    monkeypatch.setattr(
        routes,
        "collect_file_descriptor_info",
        lambda: FileDescriptorInfo(
            pid=123,
            open_fd_count=42,
            open_handle_count=None,
            fd_limit_soft=1024,
            fd_limit_hard=4096,
            fd_usage_ratio=0.041,
            connection_count=3,
            connections_by_status={"ESTABLISHED": 2, "LISTEN": 1},
            connections_by_protocol={"tcp4": 3},
            connections_by_local_port={"8110": 3},
            status="ok",
        ),
    )

    response = info_api_client.get("/info/fds")

    assert response.status_code == 200
    data = response.json()
    assert data["pid"] == 123
    assert data["open_fd_count"] == 42
    assert data["fd_limit_soft"] == 1024
    assert data["connections_by_status"] == {"ESTABLISHED": 2, "LISTEN": 1}
    assert data["connections_by_local_port"] == {"8110": 3}


async def test_get_info_uses_response_cache_for_identical_queries(
    info_api_client,
    monkeypatch: pytest.MonkeyPatch,
):
    from fast_domain.info import service

    database_calls = 0
    assets_calls = 0

    async def fake_database_info(session, *, include_database_size: bool = False):
        nonlocal database_calls
        database_calls += 1
        return await service._collect_database_info_async_original(
            session,
            include_database_size=include_database_size,
        )

    async def fake_asset_info(session, *, include_assets_fs: bool):
        nonlocal assets_calls
        assets_calls += 1
        return await service._collect_asset_info_with_phase_async_original(
            session,
            include_assets_fs=include_assets_fs,
        )

    monkeypatch.setattr(
        service,
        "_collect_database_info_async_original",
        service._collect_database_info_async,
        raising=False,
    )
    monkeypatch.setattr(
        service,
        "_collect_asset_info_with_phase_async_original",
        service._collect_asset_info_with_phase_async,
        raising=False,
    )
    monkeypatch.setattr(service, "_collect_database_info_async", fake_database_info)
    monkeypatch.setattr(
        service, "_collect_asset_info_with_phase_async", fake_asset_info
    )

    first = info_api_client.get("/info")
    second = info_api_client.get("/info")

    assert first.status_code == 200
    assert second.status_code == 200
    assert database_calls == 1
    assert assets_calls == 1
    assert (
        first.json()["response_cache_refresh_at"]
        == second.json()["response_cache_refresh_at"]
    )


async def test_get_info_separates_response_cache_by_query_parameters(
    info_api_client,
    monkeypatch: pytest.MonkeyPatch,
):
    from fast_domain.info import cache, service

    database_flags: list[bool] = []

    async def fake_database_info(session, *, include_database_size: bool = False):
        database_flags.append(include_database_size)
        return await service._collect_database_info_async_original(
            session,
            include_database_size=include_database_size,
        )

    monkeypatch.setattr(
        service,
        "_collect_database_info_async_original",
        service._collect_database_info_async,
        raising=False,
    )
    monkeypatch.setattr(service, "_collect_database_info_async", fake_database_info)

    first = info_api_client.get("/info?include_database_size=false")
    second = info_api_client.get("/info?include_database_size=true")

    assert first.status_code == 200
    assert second.status_code == 200
    assert database_flags == [False, True]
    # response_cache_refresh_at is a wall-clock deadline, not an identity, so
    # two distinct cache entries may legitimately carry the same value.
    # Assert the separation directly against the cache instead.
    assert set(cache.runtime_info_cache) >= {(True, False), (True, True)}
    first_cached = cache.runtime_info_cache[(True, False)][1]
    second_cached = cache.runtime_info_cache[(True, True)][1]
    assert first_cached is not second_cached
