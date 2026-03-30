# Issue: #057 auth の admin 向けユーザ管理と role ベース認可への整理

## ステータス
- **作成日**: 2026-03-30
- **優先度**: 高
- **複雑度**: 高

## 問題説明
`auth` にはユーザ追加機能があるが、admin が次を行うための仕様と実装が未整理である。

- ユーザ一覧
- 任意ユーザの更新
- 任意ユーザの削除

現状の実装は FastAPI Users を認証基盤として使いながら、fast-domain 独自の `role` 認可も併用している。そのため、admin 概念が次の 2 系統に分かれている。

- FastAPI Users 標準の `is_superuser`
- fast-domain 独自の `role="admin"`

将来的に `editor` / `operator` / `support` / `auditor` のような複数ロールを追加する方針であるため、認可モデルは `is_superuser` 中心ではなく、fast-domain 独自の role ベースへ整理する必要がある。

## 現状調査
### 現状の API

- `POST /auth/register`
- `POST /auth/login`
- `POST /auth/logout`
- `GET /auth/me`
- `PATCH /auth/profile`
- `fastapi_users.get_users_router(...)` による `/auth/users/*`

### 現状の実装

- [routes.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/api/routes.py)
  - `/auth/register` は FastAPI Users 標準 register router を利用
  - `/auth/users/*` は FastAPI Users 標準 users router をそのまま mount
  - fast-domain 独自の admin 向けユーザ管理 endpoint は未実装
- [models.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/models.py)
  - `User.role` と `User.is_superuser` が併存
  - `has_role()` は `is_superuser=True` を全権限として扱う
- [dependencies.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/dependencies.py)
  - `require_admin()` は `has_role(UserRole.ADMIN)` ベース
  - 独自 endpoint 側は role ベース認可が使える
- [schemas.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/schemas.py)
  - `UserCreate` が `role` を受け取れる
  - 公開 register からの role 指定をどう扱うかが未整理
- [conftest.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/conftest.py)
  - `admin_user` fixture は `role="admin"` かつ `is_superuser=True`
  - テスト上でも admin 概念が二重化している

### 現状の問題点

1. admin 権限の基準が `role` と `is_superuser` に分かれている
2. FastAPI Users 標準 `/auth/users/*` は role ベース認可の設計と一致しない
3. 公開 register で `role` をどこまで許可するかが曖昧
4. admin 向けユーザ管理の期待動作が guide と test に固定されていない

## 採用方針
### 方針の結論

認証は FastAPI Users を継続利用する。  
認可は fast-domain 独自の role ベースへ寄せる。  
admin 向けユーザ管理は FastAPI Users 標準 `/auth/users/*` に依存せず、fast-domain 側の独自 endpoint として定義する。

### この方針を採る理由

1. 将来的に boolean の `is_superuser` では表現できない複数ロールが必要
2. `admin` / `editor` / `operator` / `support` / `auditor` を同一基盤で扱いたい
3. FastAPI Users は認証基盤としては有効だが、業務認可の中心には向いていない
4. role ベース認可を fast-domain 側で統一した方が、docs / tests / endpoint 設計を一貫させやすい

## 設計方針
### 1. 認証と認可を分離する

- 認証
  - FastAPI Users を継続利用する
  - login / logout / current user の基盤は維持する
- 認可
  - fast-domain 側の `role` を正とする
  - endpoint 保護は `require_role(...)` / `require_admin()` を使う

### 2. admin 管理機能は独自 endpoint に寄せる

FastAPI Users 標準 `/auth/users/*` を admin 業務 API の正式入口にしない。  
代わりに fast-domain で次を明示的に定義する。

- admin 用ユーザ一覧 endpoint
- admin 用ユーザ更新 endpoint
- admin 用ユーザ削除 endpoint

### 3. `is_superuser` は主権限として扱わない

- 認可判断の中心は `role`
- `is_superuser` は DB / FastAPI Users 互換のため当面カラムとしては残す
- ただし fast-domain の endpoint 認可・業務ルール・新規実装では使わない
- 新規実装で `is_superuser` を要件にしない
- `has_role()` などの role 判定から `is_superuser` 優遇を外す方針で進める

### 4. register は一般ユーザ作成に限定する

- 公開 `register` では任意 role を受け付けない
- 一般登録時は `default_user_role` へ正規化する
- admin 作成や role 変更は admin 管理 API または専用運用導線で行う

### 5. 追加導線を公開登録と admin 作成で分離する

- 公開追加
  - `POST /auth/register`
  - 一般ユーザ作成専用
  - role は入力させない、または受け取っても `default_user_role` に正規化する
- 管理追加
  - `POST /auth/admin/users`
  - admin のみ利用可能
  - admin が role を指定してユーザを作成する
  - `is_superuser` は入力項目に含めない
### 6. role 追加に耐える設計にする

当面の admin 管理機能だけで閉じず、将来ロール追加時に破綻しない設計にする。

- `admin`: ユーザ管理と全体管理
- `editor`: コンテンツ編集
- `operator`: 運用タスク
- `support`: 一部ユーザ調査・更新
- `auditor`: 閲覧専用

必要に応じて、将来的には role だけでなく permission 粒度へ展開できる構造を意識する。

## API 設計案
### admin 用ユーザ管理 endpoint

候補:

- `POST /auth/admin/users`
- `GET /auth/admin/users`
- `PATCH /auth/admin/users/{user_id}`
- `DELETE /auth/admin/users/{user_id}`

備考:

- すべて `require_admin()` で保護する
- まずは admin のみを許可し、他ロールへの細分化は次フェーズで検討する
- FastAPI Users 標準 `/auth/users/*` は consumer project 向けの正式 API としては案内しない

### admin 作成 API の初期項目案

- `email`
- `password`
- `display_name`
- `role`
- `avatar_url` は任意
- `is_active` は任意、未指定時は `True`
- `is_superuser` は受け付けない

### 更新可能項目の初期案

- `display_name`
- `role`
- `is_active`
- `avatar_url`
- `email` は初期スコープでは更新不可
- `password` は初期スコープでは更新不可
- `password` を扱う場合は別 endpoint に分離する案を優先

## 実装ポリシー
### 互換性

- 既存の login / logout / me / profile は壊さない
- `create_admin` 系の既存導線は即時削除しない
- 段階的に role ベース認可へ寄せる

### テスト

[testing/README.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/testing/README.md) に従い、認可差分は integration test を主とする。

最低限の期待ケース:

- 未認証: `401`
- 一般ユーザ: `403`
- admin: `200` または `204`

### ドキュメント

- auth guide
- implementation check
- client guide

上記を現行実装に合わせて更新する。

## フェーズ計画
### Phase 1: 権限モデルの固定

目的:

- role ベース認可を正式方針として固定する
- `is_superuser` の位置づけを整理する

作業:

1. admin 判定は `role` を主とする方針を docs に明記
2. `is_superuser` はカラムとして残すが新規認可要件から外す方針を決める
3. 既存 fixture / helper / guide の前提を洗い出す

チェックシート:

- [ ] admin 権限の正が `role` であると issue に明記されている
- [ ] `is_superuser` の扱いが「カラムは残すが主判定ではない」と整理されている
- [ ] 将来ロール追加の前提が issue に反映されている
- [ ] 既存の auth fixture が二重権限前提であることを把握している

### Phase 2: 公開 register の権限制御整理

目的:

- 公開 register からの権限昇格を止める
- 公開登録と admin 作成を分離する

作業:

1. `UserCreate` / register flow で role の入力方針を決める
2. 公開 register では `default_user_role` に正規化する
3. admin 用ユーザ作成 API を独立させる
4. role を変更できる導線を admin 管理 API に寄せる

チェックシート:

- [ ] 公開 register で `admin` を指定しても昇格しない
- [ ] default role の適用箇所が一箇所に整理されている
- [ ] `POST /auth/register` と `POST /auth/admin/users` の責務が分離されている
- [ ] admin 作成 API で `is_superuser` を入力させない
- [ ] 既存 consumer project への影響を確認している
- [ ] register の request/response 契約が docs に反映される見込みがある

### Phase 3: admin ユーザ管理 API の追加

目的:

- admin による追加・一覧・更新・削除を role ベースで提供する

作業:

1. `POST /auth/admin/users` を追加
2. `GET /auth/admin/users` を追加
3. `PATCH /auth/admin/users/{user_id}` を追加
4. `DELETE /auth/admin/users/{user_id}` を追加
5. 作成可能項目・更新可能項目・禁止項目を固定

チェックシート:

- [ ] 追加 API が admin のみ利用可能
- [ ] 一覧 API が admin のみ利用可能
- [ ] 更新 API が admin のみ利用可能
- [ ] 削除 API が admin のみ利用可能
- [ ] 追加 API で `role` 指定ができる
- [ ] 追加 API で `is_superuser` を受け付けない
- [ ] 一般ユーザはすべて `403`
- [ ] 未認証はすべて `401`
- [ ] 自分自身の削除可否を仕様として決めている
- [ ] `email` の更新不可方針を固定している
- [ ] `password` の別 endpoint 方針または未対応方針を固定している

### Phase 4: テスト整備

目的:

- 認可差分と API 契約を integration test で固定する

作業:

1. admin 用追加・一覧・更新・削除の integration test を追加
2. register の権限昇格防止 test を追加
3. 必要に応じて unit test で validator / normalization を補強

チェックシート:

- [ ] 追加 API に `401/403/201` のテストがある
- [ ] 一覧 API に `401/403/200` のテストがある
- [ ] 更新 API に `401/403/200` のテストがある
- [ ] 削除 API に `401/403/204` または `200` のテストがある
- [ ] register から admin を作れないことをテストしている
- [ ] admin 作成 API から role 指定ユーザを作れることをテストしている
- [ ] fixture が新しい role 方針に整合している

### Phase 5: docs と運用導線の更新

目的:

- guide と実装の整合を取る

作業:

1. auth guide を更新
2. implementation check を更新
3. client guide に admin 管理 API を追加
4. 不要になった `/auth/users/*` 前提の記述を見直す

チェックシート:

- [ ] guide に admin 管理 API が記載されている
- [ ] role ベース認可方針が明記されている
- [ ] `is_superuser` の位置づけが誤解なく説明されている
- [ ] テストガイドの auth パターンと矛盾しない

## オープン項目
- admin 作成 API の response に何を返すか
- password 更新を別 endpoint に分けるか
- admin が自分自身を削除できるか
- 一覧 API に pagination / filter / sort を初期実装で含めるか
- `is_superuser` カラムを将来どのタイミングで廃止するか

## 完了基準
- role ベース認可を正式方針として docs に固定できている
- 公開 register から権限昇格できない
- admin 向け追加・一覧・更新・削除 API が role ベースで提供されている
- `401/403/成功系` の integration test が揃っている
- auth 関連 guide が現行実装と一致している

## 関連ドキュメント
- [auth/README.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/README.md)
- [auth/implementation_check.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/implementation_check.md)
- [testing/README.md](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/testing/README.md)
- [routes.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/api/routes.py)
- [models.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/models.py)
- [dependencies.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/dependencies.py)
- [schemas.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/schemas.py)
- [test_auth_integration.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/integration_tests/test_auth_integration.py)
- [test_auth_decorator_crud_integration.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/integration_tests/test_auth_decorator_crud_integration.py)
- [conftest.py](C:/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/conftest.py)
