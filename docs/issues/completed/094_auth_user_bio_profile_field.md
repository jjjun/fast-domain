# Issue: auth user bio profile field

## ステータス
- **作成日**: 2026-04-28
- **完了日**: 2026-04-28
- **優先度**: 中
- **複雑度**: 低

## 問題説明
`auth_users` の公開プロフィール項目は `display_name` と `avatar_url` のみで、自己紹介を保存・返却する標準フィールドがない。

## 期待される動作
ユーザ作成、現在ユーザ取得、プロフィール更新、admin ユーザ管理 API で任意の `bio` を扱える。

## 実装内容
1. `User.bio` を nullable 文字列として追加した。
2. `MeResponse` / `ManagedUserRead` / `UserCreate` / `PublicUserCreate` / `AdminUserCreate` / `UserUpdate` / `AdminUserUpdate` / `ProfileResponse` / `ProfileUpdateRequest` に `bio` を追加した。
3. 登録、admin 作成・更新、プロフィール更新で `bio` を保存・返却するようにした。
4. Alembic migration で `auth_users.bio` を追加した。
5. auth guide と client guide に `bio` の契約を追記した。

## 完了基準
- `bio` は任意項目で、最大 1000 文字。
- 空白のみの `bio` は保存時に `None` へ正規化される。
- auth 関連 unit / integration tests が通る。

## 関連ドキュメント
- `docs/guides/auth/README.md`
- `docs/guides/auth/client_guide.md`
- `docs/guides/auth/implementation_check.md`
