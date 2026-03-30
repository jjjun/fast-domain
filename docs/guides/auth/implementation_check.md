# Authentication Implementation Check

Last updated: 2026-03-30

## Current Structure

### Core auth
- User model: `src/fast_domain/auth/models.py`
- schemas: `src/fast_domain/auth/schemas.py`
- backend: `src/fast_domain/auth/backend.py`
- manager: `src/fast_domain/auth/manager.py`
- API: `src/fast_domain/auth/api/routes.py`
- decorators: `src/fast_domain/auth/decorators.py`
- dependencies: `src/fast_domain/auth/dependencies.py`

### Default admin creation
- script: `src/fast_domain/auth/scripts/create_admin.py`
- Invoke task: `src/fast_domain/auth/tasks/auth.py`
- Invoke name: `auth.create-admin`
- guide: [default_user_creation.md](./default_user_creation.md)

## Current Auth Policy

### Authentication

`fast_domain.auth` uses FastAPI Users for:

- login
- token and cookie transport
- current user dependencies
- password hashing and user manager flow

### Authorization

Authorization is now centered on fast-domain's `role` field.

- `User.role` is the primary authorization source
- `require_role(...)` and `require_admin()` are the main enforcement helpers
- `is_superuser` remains on the model for DB / FastAPI Users compatibility
- new fast-domain authorization logic must not depend on `is_superuser`

### Public registration

Public registration is limited to general users.

- endpoint: `POST /auth/register`
- request schema: `PublicUserCreate`
- role input is not accepted as part of the public contract
- created users are normalized to `config.auth.default_user_role`

### Admin user management

Admin-managed user operations are exposed through fast-domain specific endpoints.

- `POST /auth/admin/users`
- `GET /auth/admin/users`
- `PATCH /auth/admin/users/{user_id}`
- `DELETE /auth/admin/users/{user_id}`

These endpoints are protected by `require_admin()` and therefore follow role-based authorization.

## AuthConfig Fields In Active Use

- `auth.enable`
- `auth.secret_key`
- `auth.algorithm`
- `auth.access_token_expire_minutes`
- `auth.enable_bearer`
- `auth.enable_cookie`
- `auth.cookie_name`
- `auth.cookie_secure`
- `auth.cookie_httponly`
- `auth.cookie_samesite`
- `auth.default_user_role`
- `auth.allow_user_registration`
- `auth.default_admin_email`
- `auth.default_admin_password`
- `auth.default_admin_role`
- `auth.base_path`

## Dependency Usage

- `get_current_active_user`
  - authenticated user required
- `get_current_user_with_role(...)`
  - role-based enforcement
- `require_admin()`
  - admin-only fast-domain routes
- `get_optional_user`
  - optional auth flows such as media delivery

## Router Notes

- `create_auth_router()` calls `configure_auth()` during router creation
- `create_auth_test_client()` also refreshes auth configuration for test-specific config
- Bearer and Cookie backends are both supported
- FastAPI Users standard `/auth/users/*` is not the main admin management API in fast-domain

## Tests That Cover Current Auth Behavior

- `tests/unit_tests/test_auth_models.py`
- `tests/unit_tests/test_auth_schemas.py`
- `tests/unit_tests/test_auth_decorators.py`
- `tests/integration_tests/test_auth_integration.py`
- `tests/integration_tests/test_cookie_auth.py`
- `tests/integration_tests/test_optional_auth.py`
- `tests/integration_tests/test_create_admin_command.py`

Main verified behaviors:

1. public registration creates a general user role
2. public registration cannot escalate to admin by passing `role`
3. role-based admin endpoints return `401/403/success` as expected
4. profile update works independently from admin management
5. Bearer and Cookie auth continue to work together

## Feature Declaration

auth feature declaration:

- router: `fast_domain.auth.api`
- task package: `fast_domain.auth.tasks`
- model location: `fast_domain.auth`

With `config.auth.enable = True`, the auth router and `auth.create-admin` task are resolved through feature declaration.

## Related Documents

- [Authentication Guide](./README.md)
- [Default User Creation](./default_user_creation.md)
- [Testing Guide](../testing/README.md)
