# Issue: auth API routes の endpoint 単位分割

## ステータス

- **作成日**: 2026-05-06
- **完了日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 中

## 背景

`create_auth_router()` が login / logout / register / admin CRUD / profile / JWKS を
1 ファイルに抱えており、endpoint ごとの責務境界が読みにくくなっていた。

## 対応内容

- `fast_domain.auth.api.routes` を package 化し、既存 import 互換を維持した。
  - `from fast_domain.auth.api.routes import create_auth_router`
  - `from fast_domain.auth.api import ROUTERS, create_auth_router`
- endpoint 実装を責務別 module に分割した。
  - `login.py`: login/logout
  - `register.py`: public registration
  - `admin.py`: admin user CRUD
  - `profile.py`: `/me` and `/profile`
  - `jwks.py`: JWKS endpoint
  - `_shared.py`: shared response/error helpers
- `routes/__init__.py` は `create_auth_router()` による router aggregation に限定した。
- endpoint path / method / response schema / OpenAPI metadata は維持した。

## 検証

- `poetry run pytest tests/unit_tests/invoke/test_io_capture.py tests/unit_tests/cli/test_formatting.py tests/unit_tests/test_routes.py tests/unit_tests/test_auth_schemas.py -q`
  - 48 passed
- `poetry run pytest tests/integration_tests/test_auth_integration.py tests/integration_tests/test_cookie_auth.py tests/integration_tests/test_auth_decorator_crud_integration.py -q`
  - 40 passed
- `poetry run invoke auth.status`
  - ok
- `poetry run invoke auth.doctor`
  - ok

## 関連ファイル

- [src/fast_domain/auth/api/routes/__init__.py](../../../src/fast_domain/auth/api/routes/__init__.py)
- [src/fast_domain/auth/api/routes/login.py](../../../src/fast_domain/auth/api/routes/login.py)
- [src/fast_domain/auth/api/routes/register.py](../../../src/fast_domain/auth/api/routes/register.py)
- [src/fast_domain/auth/api/routes/admin.py](../../../src/fast_domain/auth/api/routes/admin.py)
- [src/fast_domain/auth/api/routes/profile.py](../../../src/fast_domain/auth/api/routes/profile.py)
- [src/fast_domain/auth/api/routes/jwks.py](../../../src/fast_domain/auth/api/routes/jwks.py)
- [src/fast_domain/auth/api/routes/_shared.py](../../../src/fast_domain/auth/api/routes/_shared.py)
