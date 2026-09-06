"""Unit tests for UserManager.create()'s tenant resolution (issue #384).

`get_user_manager_for(tenant)` is a documented public dependency factory
bound to an explicit tenant (docs/guides/auth/README.md). A caller that binds
it to one tenant but supplies a `UserCreate` with no tenant (or a different
one) must not have the row land in the wrong tenant.
"""

import pytest

from fast_domain.auth.manager import TenantScopedUserDatabase, get_user_manager_for
from fast_domain.auth.models import User
from fast_domain.auth.schemas import UserCreate


@pytest.fixture(autouse=True)
def _auth_secret(test_config):
    test_config.auth.secret_key = "test-auth-manager-secret"


@pytest.mark.asyncio
async def test_create_binds_tenant_from_manager_when_schema_tenant_omitted(async_db_test):
    user_manager = await get_user_manager_for("acme")(session=async_db_test)
    user_create = UserCreate(
        email="acme-no-tenant@example.com",
        password="password123",
        display_name="Acme User",
        role="user",
    )

    user = await user_manager.create(user_create)

    assert user.tenant == "acme"


@pytest.mark.asyncio
async def test_create_rejects_explicit_tenant_disagreeing_with_binding(async_db_test):
    user_manager = await get_user_manager_for("acme")(session=async_db_test)
    user_create = UserCreate(
        email="acme-wrong-tenant@example.com",
        password="password123",
        display_name="Acme User",
        role="user",
        tenant="default",
    )

    with pytest.raises(ValueError, match="CREATE_TENANT_MISMATCH"):
        await user_manager.create(user_create)


@pytest.mark.asyncio
async def test_tenant_scoped_user_database_rejects_mismatched_create_dict(async_db_test):
    user_db = TenantScopedUserDatabase(async_db_test, User, "acme")

    with pytest.raises(ValueError, match="CREATE_TENANT_MISMATCH"):
        await user_db.create(
            {
                "email": "acme-direct@example.com",
                "hashed_password": "hashed",
                "display_name": "Acme Direct",
                "role": "user",
                "tenant": "default",
            }
        )
