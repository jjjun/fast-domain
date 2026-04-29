# Authentication Guide

`fast_domain.auth` provides FastAPI Users based authentication with Bearer and Cookie backends.

## Main Components

- config: `src/fast_domain/auth/config.py`
- backend: `src/fast_domain/auth/backend.py`
- dependencies: `src/fast_domain/auth/dependencies.py`
- API: `src/fast_domain/auth/api/routes.py`
- models: `src/fast_domain/auth/models.py`

## Core Endpoints

Default base path:

```text
/auth
```

Main endpoints:

- `POST /auth/login`
- `POST /auth/logout`
- `POST /auth/register`
- `GET /auth/me`
- `PATCH /auth/profile`
- `POST /auth/admin/users`
- `GET /auth/admin/users`
- `PATCH /auth/admin/users/{user_id}`
- `DELETE /auth/admin/users/{user_id}`

Profile fields currently exposed by user responses:

- `display_name`: required public display name
- `avatar_url`: optional profile image URL
- `bio`: optional public self-introduction, max 1000 characters

## Authorization Policy

Authentication uses FastAPI Users.

Authorization uses fast-domain's `role` field.

Current policy:

- public registration creates a general user role
- admin-only business endpoints are protected with `require_admin()` / `get_current_user_with_role(...)`
- `is_superuser` remains on the user model for compatibility, but new fast-domain authorization logic should not depend on it

## Public Register And Admin Create

`POST /auth/register` is the public self-registration endpoint.

- it is for general users only
- client-provided role escalation is not part of the public contract
- the created role is normalized to `config.auth.default_user_role`

Admin-managed user creation is separate:

- `POST /auth/admin/users`
- admin only
- accepts explicit role selection for managed users

## Bearer And Cookie

The auth backend can enable Bearer, Cookie, or both.

Example:

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.enable_bearer = True
    config.auth.enable_cookie = True
    return config
```

Relevant settings:

- `config.auth.enable_bearer`
- `config.auth.enable_cookie`
- `config.auth.cookie_name`
- `config.auth.cookie_secure`
- `config.auth.cookie_httponly`
- `config.auth.cookie_samesite`

## Production Safety Checks

When `config.exec_env` is `prod` or `production` and `config.auth.enable=True`,
fast-domain now fails fast for unsafe auth defaults.

Required production settings:

- `config.auth.secret_key` must be set and must not be `CHANGE_THIS_SECRET_KEY`
- if cookie auth is enabled, `config.auth.cookie_secure` must be `True`
- public registration requires explicit opt-in:
  - `config.auth.allow_user_registration=True`
  - `config.auth.allow_user_registration_in_production=True`

Recommended production baseline:

```python
def hook_config(config):
    config.exec_env = "production"
    config.auth.enable = True
    config.auth.secret_key = os.environ["FAST_DOMAIN_AUTH_SECRET_KEY"]
    config.auth.enable_cookie = True
    config.auth.cookie_secure = True
    config.auth.allow_user_registration = False
    return config
```

`auth.create-admin` also rejects the built-in `admin123` password in production.
Set `config.auth.default_admin_password` to a project-specific strong password
before running the task.

## Current Recommendation For Asset Media

For browser media rendering, the current recommended flow is cookie-based auth.

Reason:

- browser `<img>`, `<audio>`, and `<video>` requests naturally send cookies
- browser media tags do not naturally send Bearer headers
- asset delivery now uses `GET /media/assets/{id}` with optional auth based on asset visibility

Recommended browser flow:

1. login through `/auth/login`
2. receive auth cookie
3. render `content_url` from the asset response
4. browser requests `/media/assets/{id}` with the cookie

## Dependencies

Main dependencies:

- `get_current_active_user` — active ユーザーを要求する（通常の認証保護に使用）
- `get_current_user_with_role(...)` — 指定ロールを要求する
- `require_admin()` — admin ロール専用エンドポイントに使用
- `get_optional_user` — 任意認証（未ログイン・無効 token・inactive user は None で通過）

Additional dependencies:

- `get_current_user` — active チェックなしのユーザー取得。通常は `get_current_active_user` を使うこと。FastAPI Users 内部との統合用途に限定すること。
- `get_current_verified_user` — メール検証済みユーザーを要求する。現在メール検証機能は実装されていないため、この dependency を本番コードで使用してはならない。将来のメール検証実装時に有効化される予定。
- `require_user()` — `UserRole.USER` 以上を要求する convenience dependency。現行の組み込み API では主に `require_admin()` / `get_current_user_with_role(...)` を使う。

Legacy `get_current_superuser` is removed.

- fast-domain authorization should use `role` based dependencies only
- do not add new endpoint protection based on `is_superuser`

`get_optional_user` is the key dependency for endpoints that allow both anonymous and authenticated access depending on business rules, such as media delivery with `public` / `authenticated` / `admin` visibility.

Import dependencies from their concrete module:

```python
from fast_domain.auth.dependencies import get_optional_user, require_admin
```

The `fast_domain.auth` package root intentionally avoids re-exporting runtime
dependencies to reduce circular import risk.

Compatibility schemas:

- `UserRead`
- `UserCreate`
- `UserUpdate`

These remain available for FastAPI Users compatibility. The main fast-domain
admin and profile APIs use `ManagedUserRead`, `PublicUserCreate`,
`AdminUserCreate`, `AdminUserUpdate`, and `ProfileUpdateRequest`.

## Testing Notes

For Bearer-based endpoint tests, use:

- `authenticated_request(...)`

For cookie-based endpoint tests, use:

1. `create_test_user_with_role(...)`
2. plain `client.get(...)` / `client.post(...)` after login

The login helper leaves the auth cookie on the test client, which matches browser behavior.

## Related Guides

- [Assets Guide](../assets/README.md)
- [Files Guide](../files/README.md)
- [Testing Guide](../testing/README.md)
