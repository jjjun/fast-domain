# Issue: #057 auth の admin 向けユーザ管理と role ベース認可への整理

## ステータス
- **作成日**: 2026-03-30
- **優先度**: 高
- **複雑度**: 高

## 問題説明

`auth` にはユーザ追加機能があるが、admin が次を行うための仕様と実装が未整理だった。

- ユーザ追加
- ユーザ一覧
- 任意ユーザの更新
- 任意ユーザの削除

さらに、admin 概念が次の 2 系統に分かれていた。

- FastAPI Users 標準の `is_superuser`
- fast-domain 独自の `role="admin"`

将来的に `editor` / `operator` / `support` / `auditor` などの複数ロールを追加する前提があるため、認可モデルは `is_superuser` 中心ではなく fast-domain 独自の role ベースへ整理する必要があった。

## 採用方針

- 認証は FastAPI Users を継続利用する
- 認可は fast-domain の `role` を正とする
- admin 向けユーザ管理は fast-domain 独自 endpoint として提供する
- `is_superuser` は DB / FastAPI Users 互換のため当面カラムとして残す
- ただし fast-domain の新規認可ロジックでは `is_superuser` を使わない

## 実装結果

### 認可モデル

- `User.has_role()` から `is_superuser` バイパスを撤去
- `require_admin()` / `require_role(...)` を role ベース認可として継続利用
- test fixture / helper も role ベース前提へ調整

### 公開 register と admin 作成の分離

- `POST /auth/register`
  - 一般ユーザ専用
  - role 昇格は不可
  - `default_user_role` に正規化
- `POST /auth/admin/users`
  - admin 専用
  - role 指定付きで作成可能
  - `is_superuser` は入力不可

### admin 用ユーザ管理 API

- `POST /auth/admin/users`
- `GET /auth/admin/users`
- `PATCH /auth/admin/users/{user_id}`
- `DELETE /auth/admin/users/{user_id}`

更新可能項目の初期スコープ:

- `display_name`
- `role`
- `is_active`
- `avatar_url`

初期スコープ外:

- `email`
- `password`

### create_admin 系

- `create_admin_user()` でも `is_superuser` に依存しない形へ整理
- role ベースで admin を作成する

## API 設計メモ

### 公開 register

- endpoint: `POST /auth/register`
- request schema: `PublicUserCreate`
- 一般ユーザ専用

### admin create

- endpoint: `POST /auth/admin/users`
- request schema: `AdminUserCreate`
- 主な入力:
  - `email`
  - `password`
  - `display_name`
  - `role`
  - `avatar_url` optional
  - `is_active` optional

### admin update

- endpoint: `PATCH /auth/admin/users/{user_id}`
- request schema: `AdminUserUpdate`
- 初期は `email` / `password` を扱わない

## フェーズ進捗

### Phase 1: 権限モデルの固定

- [x] admin 権限の正を `role` に固定
- [x] `is_superuser` は「カラムは残すが主判定ではない」と整理
- [x] 将来ロール追加の前提を方針に反映
- [x] auth fixture の二重権限前提を解消

### Phase 2: 公開 register の権限制御整理

- [x] 公開 register で role 昇格できないようにした
- [x] `default_user_role` 正規化を導入
- [x] `POST /auth/register` と `POST /auth/admin/users` を分離
- [x] admin 作成 API で `is_superuser` を入力させない
- [ ] consumer project 影響の棚卸し
- [x] register の契約を docs に反映

### Phase 3: admin ユーザ管理 API の追加

- [x] `POST /auth/admin/users`
- [x] `GET /auth/admin/users`
- [x] `PATCH /auth/admin/users/{user_id}`
- [x] `DELETE /auth/admin/users/{user_id}`
- [x] 追加 API で `role` 指定ができる
- [x] 追加 API で `is_superuser` を受け付けない
- [x] 一般ユーザは `403`
- [x] 未認証は `401`
- [x] admin 自己削除を禁止
- [x] `email` 更新不可方針を固定
- [x] `password` は別 endpoint または未対応方針に固定

### Phase 4: テスト整備

- [x] 追加 API の `401/403/201` を固定
- [x] 一覧 API の `401/403/200` を固定
- [x] 更新 API の `401/403/200` を固定
- [x] 削除 API の `401/403/204` を固定
- [x] register から admin を作れないことを固定
- [x] admin 作成 API から role 指定ユーザを作れることを固定
- [x] fixture を新方針に整合

### Phase 5: docs と運用導線の更新

- [x] `docs/guides/auth/README.md`
- [x] `docs/guides/auth/implementation_check.md`
- [x] `docs/guides/auth/client_guide.md`
- [ ] `/auth/users/*` 前提の残存記述の追加棚卸し

## オープン項目

- admin 作成 API の response を今のままで確定するか
- password 更新を別 endpoint に分けるか
- 一覧 API に pagination / filter / sort を入れるか
- `is_superuser` カラムを将来いつ廃止するか
- consumer project 影響の棚卸しをどこまで行うか

## 完了基準

- [x] role ベース認可を正式方針として docs に固定
- [x] 公開 register から権限昇格できない
- [x] admin 向け追加・一覧・更新・削除 API が role ベースで提供されている
- [x] `401/403/成功系` の integration test が揃っている
- [ ] auth 関連 guide の残存旧記述棚卸しが完了している

## 関連ドキュメント

- [auth/README.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/README.md)
- [auth/implementation_check.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/implementation_check.md)
- [auth/client_guide.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/client_guide.md)
- [testing/README.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/testing/README.md)
- [routes.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/api/routes.py)
- [models.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/models.py)
- [dependencies.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/dependencies.py)
- [schemas.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/schemas.py)
- [create_admin.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/scripts/create_admin.py)
- [test_auth_integration.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/integration_tests/test_auth_integration.py)
- [test_create_admin_command.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/integration_tests/test_create_admin_command.py)
