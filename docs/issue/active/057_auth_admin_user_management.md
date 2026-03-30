# Issue: #057 auth の admin 向けユーザ管理と role ベース認可への整理

## ステータス

- 作成日: 2026-03-30
- 優先度: 高
- 進捗: 実装済み、残りは consumer project 影響確認と次設計

## 背景

`auth` にはユーザ追加機能があるが、admin ユーザ向けの一覧、任意ユーザの更新、削除が不足していた。

また、admin 判定が次の 2 系統に分かれていた。

- FastAPI Users の `is_superuser`
- fast-domain 独自の `role="admin"`

今後 `editor` / `operator` / `support` / `auditor` のような複数ロールを追加する前提のため、認可の正は fast-domain の `role` に統一する。

## 採用方針

- 認証は FastAPI Users を利用し続ける
- 認可は fast-domain の `role` を正とする
- admin 向けユーザ管理は fast-domain 独自 endpoint として提供する
- `is_superuser` は DB / FastAPI Users 互換のため当面カラムとして残す
- fast-domain の認可ロジックでは `is_superuser` を使わない
- `current_superuser` / `get_current_superuser` は削除し、role ベース dependency に統一する

## 実装方針

### 認可モデル

- `User.has_role()` から `is_superuser` バイパスを削除する
- `require_admin()` / `require_role(...)` を role ベースで運用する
- fixture / helper も role ベース前提に寄せる

### 公開 register と admin 作成の分離

- `POST /auth/register`
  - 一般ユーザ専用
  - role 指定は昇格に使わせない
  - `default_user_role` に正規化する
- `POST /auth/admin/users`
  - admin 専用
  - role 指定で管理ユーザを作成できる
  - `is_superuser` は入力させない

### admin 向けユーザ管理 API

- `POST /auth/admin/users`
- `GET /auth/admin/users`
- `PATCH /auth/admin/users/{user_id}`
- `DELETE /auth/admin/users/{user_id}`

初期の更新可能項目:

- `display_name`
- `role`
- `is_active`
- `avatar_url`

初期スコープ外:

- `email`
- `password`

### create_admin 方針

- `create_admin_user()` は `is_superuser` を受け取らない
- admin 作成は `role="admin"` を正とする
- `is_superuser` は `False` 固定で保存する

## API 設計メモ

### 公開 register

- endpoint: `POST /auth/register`
- request schema: `PublicUserCreate`
- 一般ユーザのみ作成可能

### admin create

- endpoint: `POST /auth/admin/users`
- request schema: `AdminUserCreate`
- 主な入力項目
  - `email`
  - `password`
  - `display_name`
  - `role`
  - `avatar_url` optional
  - `is_active` optional

### admin update

- endpoint: `PATCH /auth/admin/users/{user_id}`
- request schema: `AdminUserUpdate`
- 初期スコープでは `email` / `password` は更新対象外

## フェーズ別チェックシート

### Phase 1: 認可モデル整理

- [x] admin 判定の正を `role` に固定
- [x] `is_superuser` は互換カラムとして残し、主認可では使わない方針に整理
- [x] 複数ロール拡張を前提にした設計へ統一
- [x] auth fixture / helper の権限前提を整理
- [x] `current_superuser` 系 dependency を削除

### Phase 2: 公開 register の権限制御

- [x] 公開 register で role 昇格できないようにした
- [x] `default_user_role` 正規化を適用
- [x] `POST /auth/register` と `POST /auth/admin/users` を分離
- [x] admin 作成 API で `is_superuser` を受け付けない
- [ ] consumer project 影響の棚卸し
- [x] register の制約を docs に反映

### Phase 3: admin ユーザ管理 API 実装

- [x] `POST /auth/admin/users`
- [x] `GET /auth/admin/users`
- [x] `PATCH /auth/admin/users/{user_id}`
- [x] `DELETE /auth/admin/users/{user_id}`
- [x] 作成 API で role 指定ができる
- [x] 作成 API で `is_superuser` を受け付けない
- [x] 一般ユーザは `403`
- [x] 未認証は `401`
- [x] admin 自身の削除を拒否
- [x] `email` 更新は初期スコープ外
- [x] `password` は別 endpoint 検討に留める

### Phase 4: テスト整備

- [x] 作成 API の `401/403/201` を確認
- [x] 一覧 API の `401/403/200` を確認
- [x] 更新 API の `401/403/200` を確認
- [x] 削除 API の `401/403/204` を確認
- [x] register から admin を作れないことを確認
- [x] admin 作成 API から role 指定ユーザを作れることを確認
- [x] fixture 変更後のテストを通過

### Phase 5: docs と周辺整理

- [x] `docs/guides/auth/README.md`
- [x] `docs/guides/auth/implementation_check.md`
- [x] `docs/guides/auth/client_guide.md`
- [x] `current_superuser` 廃止方針を docs に反映
- [x] `/auth/users/*` 前提の追加棚卸し

## `/auth/users/*` 棚卸し結果

- 現行コードと現行テストから `/auth/users/*` 前提の利用は除去済み
- 現在残る参照は次に限定される
  - `docs/guides/auth/implementation_check.md`
    - FastAPI Users 標準 router は main admin API ではない、という説明
  - `docs/issue/completed/035_auth_user_profile_extension.md`
    - 過去 issue の履歴記述

## オープン項目

- admin 作成 API の response 仕様をこのまま固定するか
- password 更新を別 endpoint にするか
- 一覧 API に pagination / filter / sort を入れるか
- `is_superuser` カラムを将来いつ廃止するか
- consumer project 影響の確認をどこまで行うか

## 完了条件

- [x] role ベース認可を主経路として docs とコードに反映されている
- [x] 公開 register から権限昇格できない
- [x] admin 向けの作成 / 一覧 / 更新 / 削除 API が role ベースで提供されている
- [x] `401/403/正常系` の integration test が通っている
- [ ] consumer project 影響の棚卸しが完了している

## 関連ドキュメント

- [auth/README.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/README.md)
- [auth/implementation_check.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/implementation_check.md)
- [auth/client_guide.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/client_guide.md)
- [tmp/mine_py_auth_admin_user_management_migration_2026-03-30.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/tmp/mine_py_auth_admin_user_management_migration_2026-03-30.md)
- [testing/README.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/testing/README.md)
- [routes.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/api/routes.py)
- [models.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/models.py)
- [dependencies.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/dependencies.py)
- [schemas.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/schemas.py)
- [create_admin.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/scripts/create_admin.py)
- [test_auth_integration.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/integration_tests/test_auth_integration.py)
- [test_create_admin_command.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/integration_tests/test_create_admin_command.py)
