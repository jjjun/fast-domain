# Issue: #035 auth_users の公開プロフィール最小拡張

## ステータス
- **作成日**: 2026-03-24
- **完了日**: 2026-03-27
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed

## 問題説明

fast-domain の標準 `auth_users` は認証に必要な最小フィールドのみを持っており、consumer project が公開表示に必要なプロフィール情報を自然に扱えません。

今回の起点は mine-py の recent reviews / user status 表示要件で、reviewer 名やアイコン URL を返したいにもかかわらず、現状は `email` を表示名代わりに流用するしかない状態です。この問題は project 個別実装よりも、fast-domain 標準 User モデルの責務として解消するのが妥当です。

一方で、ここで `username` や profile 専用機能まで一度に入れると責務が広がりすぎます。まずは「公開表示に必要な最小情報」と、その更新専用 API に絞って標準拡張する方が妥当です。

## 期待される動作

- fast-domain 標準 `auth_users` に公開表示用の最小プロフィール情報を持てる
- `GET /auth/me` とプロフィール更新専用 API から同じ情報を取得・更新できる
- 既存ユーザーには migration / backfill で妥当な `display_name` が入る
- consumer project が `email` を表示用途に流用しなくて済む

## 設計方針

### 採用する最小スコープ

標準 User に追加するのは次の 2 項目に限定する。

- `display_name`
- `avatar_url`

### 今回は見送る項目

次は別 issue に分離し、この issue には含めない。

- `username`
- `bio`
- profile visibility
- social links
- header image
- profile 専用テーブル化

### フィールド仕様

1. `display_name`
- 型は `String(100)` を第一候補とする
- 最終的には `nullable=False`
- 一意制約は付けない
- index は付けない

2. `avatar_url`
- 型は `String(500)` を第一候補とする
- `nullable=True`
- 保存値は `None` / 外部 URL / asset URL を許容する

### API 互換方針

- `UserRead` に `display_name`, `avatar_url` を追加する
- `UserUpdate` に `display_name`, `avatar_url` を追加する
- `MeResponse` に `display_name`, `avatar_url` を追加する
- `UserCreate.display_name` は required にする
- プロフィール更新専用 endpoint を追加する

このプロジェクトは未公開で後方互換を優先しないため、register 時点で `display_name` 入力を必須に寄せる。既存データ移行のため migration 時 backfill は行うが、新規 API 契約としては必須扱いに揃える。

### 初期値 / backfill 方針

- 新規登録時:
  - `display_name` を必須入力とする
- 既存ユーザー:
  - migration 内で backfill する
  - 必要最小限の正規化のみ行う
  - 空文字回避と長さ制限の考慮を入れる

## 実装計画

1. auth モデル拡張方針を固定する
- `src/fast_domain/auth/models.py` の標準 `User` に `display_name` / `avatar_url` を追加する
- `display_name` は公開表示名であり、一意識別子ではないことをコードとドキュメントで明示する

2. schema / route 契約を拡張する
- `src/fast_domain/auth/schemas.py` の `UserRead`, `UserCreate`, `UserUpdate`, `MeResponse` を更新する
- `src/fast_domain/auth/routes.py` の `/auth/me` response を新フィールド込みで返す
- `display_name` / `avatar_url` 更新専用の request/response schema を追加する
- プロフィール更新専用 endpoint は `PATCH /auth/profile` を第一候補とする

3. プロフィール更新 endpoint を追加する
- `src/fast_domain/auth/routes.py` に、認証済みユーザー自身が `display_name` / `avatar_url` を更新できる endpoint を追加する
- profile 用 endpoint は用途を明示し、汎用 `PATCH /auth/users/me` とは責務を分ける
- `avatar_url` は URL 文字列更新を扱い、画像 upload 機能まではこの issue に含めない

4. register / update のバリデーションを整理する
- `display_name` は register 時に必須とする
- 更新時は `display_name` と `avatar_url` の部分更新を許可する
- 値の長さと空文字の扱いを schema 側で明確化する

5. migration を追加する
- `alembic/versions/` に `auth_users.display_name` / `avatar_url` 追加 migration を作成する
- 手順は「nullable 追加 → backfill → `display_name` を not null 化」を基本とする
- 既存データの backfill は email local part ベースで実施する

6. テストを追加する
- Unit Tests:
  - `tests/unit_tests/test_auth_models.py`
  - `tests/unit_tests/test_auth_schemas.py`
  - profile update request/response schema の unit test を追加する
- Integration Tests:
  - `tests/integration_tests/test_auth_integration.py`
  - register 時に `display_name` 必須であることの確認
  - `/auth/me` の response 拡張
  - `PATCH /auth/profile` の更新確認
  - `display_name` / `avatar_url` の永続化確認

7. auth ガイドを更新する
- `docs/guides/auth/README.md`
- `docs/guides/auth/client_guide.md`
- register payload と `/auth/me` response の新仕様を追記する
- `display_name` は register 必須であることを明記する
- `PATCH /auth/profile` の用途と request 形式を追記する
- `avatar_url` は URL 文字列保管のみであることを明記する

## 完了基準

- `auth_users` に `display_name` と `avatar_url` が追加されている
- `display_name` は DB 上 `NOT NULL`、`avatar_url` は nullable である
- `UserRead` / `UserUpdate` / `MeResponse` が新フィールドを返す
- `UserCreate.display_name` は required である
- `/auth/me` から `display_name` / `avatar_url` を確認できる
- `PATCH /auth/profile` で認証済みユーザー自身が `display_name` / `avatar_url` を更新できる
- 既存ユーザーに対する backfill を含む migration がある
- auth の unit / integration tests が追加または更新されている
- auth ガイドが更新されている

## 検討事項

- `avatar_url` の正本を将来どこに置くかは本 issue では固定しない
- `username` 導入は別 issue に分離する
- profile 専用テーブルが必要なほど責務が増える場合は、この最小拡張の次段で設計する

## 関連ドキュメント

- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/guides/tmp/fast_domain_auth_users_profile_extension_proposal.md`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/auth/README.md`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/testing/README.md`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/models.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/schemas.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/routes.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/auth/manager.py`
