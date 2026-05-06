# Issue: auth API routes の endpoint 単位分割

## ステータス
- **作成日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 中

## 背景

`docs/issues/active/118_auth_refactoring_jwt_ops_followup.md` の follow-up。

#118 では auth リファクタリングのうち、デッドコード除去、config / normalization 集約、
JWT strategy cache、cookie helper、router factory 遅延構築までは対応した。
一方で `src/fast_domain/auth/api/routes.py` の endpoint 単位分割は差分が大きく、
review 単位を分けるべきため未対応として残した。

現在 `create_auth_router()` は login / logout / register / admin CRUD / profile / JWKS を
1 ファイル・1 クロージャ内に持っている。挙動は整理済みだが、責務境界が読み取りづらい。

## 問題説明

`src/fast_domain/auth/api/routes.py` は以下の責務を同時に持つ。

- login / logout
- public register
- admin user CRUD
- current user / profile
- JWKS endpoint
- shared response conversion / password error handling
- root router aggregation

このため、auth endpoint の追加・変更時に差分が集中しやすく、JWT / Cookie / admin / profile の
関心が混ざって review しづらい。

## 期待される動作

- 外部 API の path / method / response schema / OpenAPI contract は変更しない
- `create_auth_router()` は引き続き `APIRouter` を返す
- `fast_domain.auth.api.ROUTERS = (create_auth_router,)` の遅延 router factory 方式を維持する
- endpoint 実装を責務単位のファイルへ分ける
- shared helper は endpoint module 間で重複しない

## 実装計画

1. `docs/guides/auth/README.md` と `docs/guides/testing/README.md` を確認する。
2. shared helper を `src/fast_domain/auth/api/_shared.py` などへ移す。
   - `to_managed_user_read`
   - `raise_invalid_password`
   - 必要なら shared response / exception helper
3. endpoint 単位で module を作成する。
   - `src/fast_domain/auth/api/routes/login.py`
   - `src/fast_domain/auth/api/routes/register.py`
   - `src/fast_domain/auth/api/routes/admin.py`
   - `src/fast_domain/auth/api/routes/profile.py`
   - `src/fast_domain/auth/api/routes/jwks.py`
4. `src/fast_domain/auth/api/routes.py` は aggregator として薄くし、`include_router` で統合する。
5. 既存 import 互換性を確認する。
   - `from fast_domain.auth.api.routes import create_auth_router`
   - `from fast_domain.auth.api import ROUTERS, create_auth_router`
6. endpoint contract と OpenAPI contract の既存テストを実行する。

## 完了基準

- `src/fast_domain/auth/api/routes.py` が aggregator 役に縮小されている
- login / logout / register / admin / profile / JWKS が別 module に分かれている
- `GET /.well-known/jwks.json` の登録条件が現行と一致している
- `POST /auth/login` の Bearer response と cookie set が現行と一致している
- public registration の enable / disable 条件が現行と一致している
- admin user CRUD の auth enforcement と response schema が現行と一致している
- profile update / `/auth/me` の response schema が現行と一致している
- `poetry run pytest tests/integration_tests/test_auth_integration.py tests/integration_tests/test_cookie_auth.py tests/integration_tests/test_auth_decorator_crud_integration.py -q` が green
- `poetry run pytest tests/unit_tests/test_routes.py tests/unit_tests/test_auth_schemas.py -q` が green
- `poetry run invoke auth.status` / `poetry run invoke auth.doctor` が引き続き動作する

## スコープ外

- `DynamicDependency` の全面置換は #121 で扱う
- auth policy / schema / endpoint path の仕様変更は行わない
- `is_superuser` カラムの削除は行わない

## 関連ドキュメント

- [docs/guides/auth/README.md](../../guides/auth/README.md)
- [docs/guides/testing/README.md](../../guides/testing/README.md)
- [#118 auth リファクタリング follow-up](./118_auth_refactoring_jwt_ops_followup.md)
