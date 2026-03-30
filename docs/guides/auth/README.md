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

- `get_current_active_user`
- `get_current_user_with_role(...)`
- `get_optional_user`

`get_optional_user` is the key dependency for endpoints that allow both anonymous and authenticated access depending on business rules, such as media delivery with `public` / `authenticated` / `admin` visibility.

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
