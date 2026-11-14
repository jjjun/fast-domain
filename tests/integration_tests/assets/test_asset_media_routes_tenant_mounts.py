from __future__ import annotations

from fastapi import FastAPI

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVisibility,
)
from fast_domain.auth.backend import configure_auth, get_jwt_strategy
from fast_domain.auth.config import TenantMount
from fast_domain.auth.models import User
from fast_domain.testing import authenticated_request, create_test_user_with_role
from tests.support.auth import two_tenant_mounts


def _tenant_media_client(
    auth_client_factory, test_config, tenant_mounts: list[TenantMount]
):
    from fast_domain.assets.api import ROUTERS
    from fast_domain.auth.api.routes import create_auth_router

    test_config.auth.enable = True
    test_config.auth.allow_user_registration = True
    test_config.auth.allow_user_registration_in_production = True
    test_config.auth.tenant_mounts = tenant_mounts

    app = FastAPI()
    app.include_router(create_auth_router())
    for router in ROUTERS:
        app.include_router(router)
    return auth_client_factory(app, tenant_mounts=tenant_mounts)


async def _create_image_asset(
    async_db_test,
    configure_upload_dirs,
    visibility: AssetVisibility,
) -> int:
    relative_path = f"assets/tenant-media/{visibility.value}.png"
    file_path = configure_upload_dirs / relative_path
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(b"image")

    asset = AssetItemModel(
        title=f"Tenant media {visibility.value}",
        type=AssetType.IMAGE,
        identity_type="test",
        identity_key=f"tenant-media-{visibility.value}",
        meta={},
        storage_path=relative_path,
        size_bytes=file_path.stat().st_size,
        note="",
        visibility=visibility,
    )
    async_db_test.add(asset)
    await async_db_test.commit()
    return asset.id


async def test_media_routes_accept_any_mount_optional_auth(
    async_db_test,
    auth_client_factory,
    configure_upload_dirs,
    test_config,
):
    tenant_mounts = two_tenant_mounts()
    client = _tenant_media_client(auth_client_factory, test_config, tenant_mounts)
    authenticated_item_id = await _create_image_asset(
        async_db_test,
        configure_upload_dirs,
        AssetVisibility.AUTHENTICATED,
    )
    admin_item_id = await _create_image_asset(
        async_db_test,
        configure_upload_dirs,
        AssetVisibility.ADMIN,
    )

    tenant_a_auth = create_test_user_with_role(
        client,
        email="tenant-media-a@example.com",
        tenant="a",
    )
    authenticated_url = f"/media/assets/{authenticated_item_id}"
    admin_url = f"/media/assets/{admin_item_id}"

    tenant_bearer_response = authenticated_request(
        client,
        "GET",
        authenticated_url,
        tenant_a_auth["access_token"],
    )
    assert tenant_bearer_response.status_code == 200

    tenant_cookie_response = client.get(authenticated_url)
    assert tenant_cookie_response.status_code == 200

    tenant_admin_response = authenticated_request(
        client,
        "GET",
        admin_url,
        tenant_a_auth["access_token"],
    )
    assert tenant_admin_response.status_code == 403

    client.cookies.clear()
    anonymous_response = client.get(authenticated_url)
    assert anonymous_response.status_code == 401

    unknown_mount = TenantMount(
        tenant="unknown",
        base_path="/unknown/auth",
        allow_user_registration=True,
        allow_user_registration_in_production=True,
    )
    test_config.auth.tenant_mounts = [*tenant_mounts, unknown_mount]
    configure_auth()
    try:
        unknown_audience_token = await get_jwt_strategy("unknown").write_token(
            User(
                id=tenant_a_auth["user"]["id"],
                email="unknown@example.com",
                hashed_password="hashed",
                role="user",
                tenant="unknown",
                display_name="Unknown User",
            )
        )
    finally:
        test_config.auth.tenant_mounts = tenant_mounts
        configure_auth()

    unknown_audience_response = authenticated_request(
        client,
        "GET",
        authenticated_url,
        unknown_audience_token,
    )
    assert unknown_audience_response.status_code == 401

    default_user_auth = create_test_user_with_role(
        client,
        email="default-media-user@example.com",
    )
    default_user_response = authenticated_request(
        client,
        "GET",
        authenticated_url,
        default_user_auth["access_token"],
    )
    assert default_user_response.status_code == 200

    default_admin = User(
        email="default-media-admin@example.com",
        hashed_password="hashed",
        role="admin",
        tenant="default",
        display_name="Default Admin",
    )
    async_db_test.add(default_admin)
    await async_db_test.commit()
    default_admin_token = await get_jwt_strategy().write_token(default_admin)
    default_admin_response = authenticated_request(
        client,
        "GET",
        admin_url,
        default_admin_token,
    )
    assert default_admin_response.status_code == 200


async def test_media_routes_deny_tenant_callers_before_type_mismatch_404(
    async_db_test,
    auth_client_factory,
    configure_upload_dirs,
    test_config,
):
    client = _tenant_media_client(auth_client_factory, test_config, two_tenant_mounts())
    authenticated_item_id = await _create_image_asset(
        async_db_test,
        configure_upload_dirs,
        AssetVisibility.AUTHENTICATED,
    )
    admin_item_id = await _create_image_asset(
        async_db_test,
        configure_upload_dirs,
        AssetVisibility.ADMIN,
    )
    tenant_a_auth = create_test_user_with_role(
        client,
        email="tenant-media-mismatch-a@example.com",
        tenant="a",
    )
    # The asset is an image, so none of these subresource routes apply to it.
    subresource_suffixes = ["/thumbnail", "/download", "/screenshot"]

    for suffix in subresource_suffixes:
        tenant_admin_denied = authenticated_request(
            client,
            "GET",
            f"/media/assets/{admin_item_id}{suffix}",
            tenant_a_auth["access_token"],
        )
        assert tenant_admin_denied.status_code == 403

        tenant_allowed = authenticated_request(
            client,
            "GET",
            f"/media/assets/{authenticated_item_id}{suffix}",
            tenant_a_auth["access_token"],
        )
        assert tenant_allowed.status_code == 404
        assert tenant_allowed.json()["detail"] == "Asset not found"

    client.cookies.clear()
    for suffix in subresource_suffixes:
        anonymous_response = client.get(f"/media/assets/{authenticated_item_id}{suffix}")
        assert anonymous_response.status_code == 401
