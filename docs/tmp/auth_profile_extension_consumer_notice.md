# fast-domain auth profile 拡張 変更通知

作成日: 2026-03-24
対象: fast-domain を利用している consumer project の担当者

## 1. 今回の変更の要点

fast-domain の標準 `auth_users` に、公開プロフィール用の最小項目を追加しました。

追加された項目:

- `display_name`
- `avatar_url`

あわせて、auth API 契約も更新されています。

- `POST /auth/register` で `display_name` が必須
- `GET /auth/me` が `display_name` / `avatar_url` を返す
- `PATCH /auth/profile` を新設

## 2. breaking changes

今回の変更は後方互換を維持していません。

### register payload

旧:

```json
{
  "email": "user@example.com",
  "password": "password123"
}
```

新:

```json
{
  "email": "user@example.com",
  "password": "password123",
  "display_name": "John Doe",
  "avatar_url": "https://example.com/avatar.png"
}
```

注意:

- `display_name` は必須
- `avatar_url` は任意
- `avatar_url` は URL 文字列保管のみ。upload 機能追加ではない

## 3. API 変更点

### `GET /auth/me`

返却に次が追加されます。

- `display_name: str`
- `avatar_url: str | null`

consumer project 側で `User` 型や session user 型を持っている場合は更新してください。

### `PATCH /auth/profile`

認証済みユーザー自身のプロフィール更新用 endpoint を追加しています。

例:

```json
{
  "display_name": "Updated Name",
  "avatar_url": "https://example.com/new-avatar.png"
}
```

用途:

- プロフィール編集画面
- account settings
- reviewer 表示名 / アイコン変更

## 4. consumer project 側で行うこと

最低限、次を確認してください。

1. register UI / client が `display_name` を送っているか
2. `GET /auth/me` の response 型を更新しているか
3. 画面上で `email` を表示名代わりに使っている箇所を `display_name` に置き換えるか
4. プロフィール編集導線が必要なら `PATCH /auth/profile` を使うか
5. avatar 表示が必要なら `avatar_url` を読むようにするか

## 5. 置換を検討すべき箇所

典型的には次のような箇所です。

- reviewer 名
- comment / review / status の投稿者表示
- account menu
- profile card
- current user summary
- frontend の auth store / session user 型

もし consumer project 側で `email` を UI 表示用に流用しているなら、今回の変更に合わせて `display_name` へ寄せるのが推奨です。

## 6. DB / migration について

fast-domain 側では `auth_users` に対して migration を追加しています。

変更内容:

- `display_name` 列を追加
- 既存ユーザーは `email` の local part で backfill
- `display_name` を `NOT NULL` 化
- `avatar_url` 列を追加

consumer project 側で fast-domain の migration を取り込む運用なら、アプリ更新前に migration 適用を行ってください。

## 7. create-admin への影響

`create-admin` 系コマンドは新仕様に追従済みです。

- `display_name` 未指定時は email local part を使って補完します

ただし、consumer project 側で `User(...)` を直接生成しているコードやテストがある場合は、`display_name` を渡さないと `NOT NULL` 制約で失敗します。

## 8. 影響を受けやすいコード

次のようなコードは見直し対象です。

### register request 型

```ts
type RegisterRequest = {
  email: string
  password: string
  display_name: string
  avatar_url?: string | null
}
```

### current user 型

```ts
type CurrentUser = {
  id: number
  email: string
  role: string
  display_name: string
  avatar_url: string | null
  is_active: boolean
  is_superuser: boolean
  is_verified: boolean
}
```

## 9. 推奨対応順

1. migration を適用
2. register client を更新
3. frontend / backend の current user 型を更新
4. `email` 表示箇所を `display_name` に置換
5. 必要ならプロフィール編集画面を `PATCH /auth/profile` に接続

## 10. 補足

今回は最小プロフィール項目だけを追加しています。次は対象外です。

- `username`
- `bio`
- social links
- profile 専用テーブル
- avatar upload 標準化

これらが必要な場合は、別件として設計する前提です。
