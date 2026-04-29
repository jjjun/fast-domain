# Issue: auth optional dependency と schema/docs 整理

## ステータス

- **作成日**: 2026-04-29
- **優先度**: 中
- **複雑度**: 中
- **起点**: `src/fast_domain/auth` / `docs/guides/auth` 調査
- **完了日**: 2026-04-29

## 問題説明

`src/fast_domain/auth` と `docs/guides/auth` を確認したところ、#069 / #087 / #094 で主要な auth 整理は進んでいる一方、optional auth の active ユーザー扱い、schema 重複、公開 API と資料の不一致が残っている。

### AUTH-1: `get_optional_user` が inactive user を返す可能性がある

- **ファイル**:
  - `src/fast_domain/auth/backend.py`
  - `src/fast_domain/auth/dependencies.py`
  - `tests/integration_tests/test_optional_auth.py`
- **概要**:
  `configure_auth()` は optional dependency を次のように構築している。

  ```python
  _current_optional_user_dependency = _fastapi_users.current_user(optional=True)
  ```

  `get_optional_user` は media delivery など「未ログインも許可するが、ログイン済みならユーザー情報を使う」用途の dependency として guide に記載されている。この用途では、認証済みユーザーとして扱う対象は active user に揃える方が自然。

  現在の実装は `active=True` を指定していないため、inactive user の token/cookie がある場合に `User` が返る可能性がある。assets media 側は `_ensure_asset_media_access()` で `not current_user.is_active` を再チェックしているが、`get_optional_user` を使う他 endpoint は同じ防御を忘れやすい。

  さらに `tests/integration_tests/test_optional_auth.py` のヘッダーには「Inactive user → returns None」と書かれているが、実際の inactive user テストは存在しない。

### DUP-1: auth response schema の共通フィールドが重複している

- **ファイル**:
  - `src/fast_domain/auth/schemas.py`
  - `src/fast_domain/auth/api/routes.py`
- **概要**:
  `MeResponse` と `ManagedUserRead` は以下の公開フィールドがほぼ一致している。

  - `id`
  - `email`
  - `role`
  - `display_name`
  - `avatar_url`
  - `bio`
  - `is_active`

  `ProfileResponse` はその subset として `id`, `email`, `display_name`, `avatar_url`, `bio` を持つ。

  スキーマ名の意味は分かれているが、同じフィールド定義・制約・example が複数箇所に散らばっており、#094 のようにプロフィール項目を増やすたびに変更漏れが起きやすい。

### DEAD-1: `require_user` と FastAPI Users 互換 schema の扱いが不明確

- **ファイル**:
  - `src/fast_domain/auth/dependencies.py`
  - `src/fast_domain/auth/schemas.py`
  - `docs/guides/auth/README.md`
  - `docs/guides/auth/implementation_check.md`
- **概要**:
  `require_user()` は `dependencies.py` に定義されているが、現行コード内の利用箇所は見当たらない。Auth Guide の dependency 一覧にも出てこない。

  また、`UserRead` / `UserUpdate` は FastAPI Users 互換の schema として残っているが、現行の fast-domain auth router では主に `ManagedUserRead`, `PublicUserCreate`, `AdminUserCreate`, `AdminUserUpdate`, `ProfileUpdateRequest` を使っている。互換用途として残すのか、未使用として削除できるのかが資料から読み取りにくい。

### DOC-1: `fast_domain.auth` package の import 例が実際の公開 API とずれている

- **ファイル**:
  - `src/fast_domain/auth/__init__.py`
  - `src/fast_domain/auth/dependencies.py`
  - `docs/guides/auth/README.md`
- **概要**:
  `src/fast_domain/auth/__init__.py` は循環 import 回避のため runtime import を行わない方針だが、`dependencies.py` の docstring example には次の import が書かれている。

  ```python
  from fast_domain.auth import get_optional_user
  ```

  実際には `__init__.py` で `get_optional_user` を re-export していないため、この例はそのままでは動かない。guide 側も「どこから import するのが推奨か」を明示した方がよい。

### DOC-2: client guide の cookie 連携例が fast-domain cookie backend との関係を説明していない

- **ファイル**:
  - `docs/guides/auth/client_guide.md`
- **概要**:
  client guide の Next.js 例は `/auth/login` の bearer token を Next.js 側の `HTTPOnly Cookie` に保存する BFF pattern を示している。一方、fast-domain 自体も `config.auth.enable_cookie=True` の場合に `/auth/login` レスポンスへ auth cookie を設定する。

  どちらの cookie を使う構成なのか、consumer project が BFF cookie と fast-domain cookie をどう選ぶべきかの説明が不足している。誤って cookie 名や保存場所を二重管理すると、ブラウザ media delivery や logout の挙動が読み取りにくくなる。

## 期待される動作

- `get_optional_user` は、未ログイン・無効 token では `None` を返し、返すユーザーは active user に限定される。
- optional auth の inactive user 挙動が integration test で固定される。
- auth response schema の共通フィールドは、意味論を保ったまま共通 base などに寄せられる。
- `require_user`, `UserRead`, `UserUpdate` は「現行 API で使う」「互換用として残す」「削除する」のいずれかがコード・資料で明確になる。
- `fast_domain.auth` から import できないものを package root から import する例として書かない。
- client guide は、fast-domain cookie backend と Next.js BFF cookie pattern の違いを説明する。

## 実装計画

1. FastAPI Users の `current_user(optional=True, active=True)` の挙動を確認し、`current_user_optional` を active user 限定へ変更できるか検証する。
2. inactive user の token/cookie で `get_optional_user` が `None` を返す integration test を追加する。
3. `MeResponse` / `ManagedUserRead` / `ProfileResponse` の共通フィールドを base schema へ寄せるか、重複を許容する理由をコメントで明確化する。
4. `require_user` の利用方針を決め、未使用なら削除候補として整理し、残すなら guide に追記する。
5. `UserRead` / `UserUpdate` の互換用途を guide に明記するか、不要なら削除とテスト更新を行う。
6. `dependencies.py` と auth guide の import 例を実際の公開 API に合わせる。
7. `client_guide.md` に fast-domain cookie backend と Next.js BFF cookie pattern の使い分けを追記する。

## 完了基準

- [x] `get_optional_user` が inactive user を authenticated user として返さない。
- [x] optional auth の inactive user 挙動を確認する test がある。
- [x] auth response schema の重複が削減されている、または重複維持の理由が明確になっている。
- [x] `require_user`, `UserRead`, `UserUpdate` の現行方針が docs と一致している。
- [x] `fast_domain.auth` package root から import できないものを package root import として案内していない。
- [x] `client_guide.md` が fast-domain cookie backend と BFF cookie pattern の違いを説明している。
- [x] auth 関連 unit / integration tests が通る。

## 実装結果

- `current_user_optional` を `current_user(optional=True, active=True)` で構築し、inactive user は `get_optional_user` から `None` として扱うようにした。
- inactive user token で optional auth endpoint が `None` を返す integration test を追加した。
- `MeResponse` / `ManagedUserRead` / `ProfileResponse` の共通項目を `UserProfileFields`, `UserIdentityProfile`, `RoleManagedUserResponse` に集約した。
- `dependencies.py` の import 例を `fast_domain.auth.dependencies` へ修正し、optional auth が inactive user を `None` にすることを明記した。
- Auth Guide / Implementation Check に `require_user` と `UserRead` / `UserCreate` / `UserUpdate` の互換用途を追記した。
- Client Guide に fast-domain cookie backend と Next.js BFF cookie pattern の使い分けを追記した。

検証:

- `poetry run pytest tests/integration_tests/test_optional_auth.py --no-cov` -> 9 passed
- `poetry run pytest tests/unit_tests/test_auth_schemas.py --no-cov` -> 23 passed
- `poetry run pytest tests/unit_tests/test_auth_config.py tests/unit_tests/test_auth_models.py tests/unit_tests/test_auth_schemas.py tests/unit_tests/test_auth_decorators.py tests/unit_tests/tasks/test_auth_tasks.py tests/integration_tests/test_auth_integration.py tests/integration_tests/test_cookie_auth.py tests/integration_tests/test_optional_auth.py tests/integration_tests/test_auth_decorator_crud_integration.py tests/integration_tests/test_create_admin_command.py --no-cov` -> 113 passed
- `poetry run python -m compileall src/fast_domain/auth` -> passed

## 関連ドキュメント

- [Authentication Guide](../../guides/auth/README.md)
- [Auth Client Guide](../../guides/auth/client_guide.md)
- [Auth Implementation Check](../../guides/auth/implementation_check.md)
- [Testing Guide](../../guides/testing/README.md)
- [Issue #057: auth の admin 向けユーザ管理と role ベース認可への整理](../completed/057_auth_admin_user_management.md)
- [Issue #069: auth リファクタリング](../completed/069_auth_refactoring_backward_compat_duplicate_performance.md)
- [Issue #087: 本番向け認証設定の安全側 fail](../completed/087_production_auth_safety_defaults.md)
- [Issue #094: auth user bio profile field](../completed/094_auth_user_bio_profile_field.md)
