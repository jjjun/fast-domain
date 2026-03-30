# mine-py 向け移行資料: auth admin user management / role ベース認可

## 概要

`fast-domain` 側で auth の admin 向けユーザ管理を整理した。

今回の要点:

- 認証は引き続き FastAPI Users ベース
- 認可の正は `role`
- `is_superuser` は互換用カラムとして残るが、権限制御には使わない
- 公開 register は一般ユーザ専用
- admin 向けユーザ管理は `/auth/admin/users*` に集約

mine-py 側では、`is_superuser` 前提や `/auth/users/*` 前提の client 実装が残っていないか確認してほしい。

## 変更点

### 1. 公開 register の扱い

- endpoint: `POST /auth/register`
- 用途: 一般ユーザの自己登録のみ
- `role` を送っても admin にはならない
- server 側で `config.auth.default_user_role` に正規化される

### 2. admin 向けユーザ管理 API

利用する endpoint:

- `POST /auth/admin/users`
- `GET /auth/admin/users`
- `PATCH /auth/admin/users/{user_id}`
- `DELETE /auth/admin/users/{user_id}`

初期スコープ:

- 作成時に `role` 指定可能
- 更新可能項目は `display_name`, `role`, `is_active`, `avatar_url`
- `email` / `password` 更新は未対応

### 3. 権限制御

- admin 判定は `role === "admin"` を基準にする
- frontend 側で `is_superuser` を見て画面制御しない
- `/auth/me` のレスポンスに `is_superuser` は残るが、互換情報として扱う

## mine-py 側で確認してほしいこと

### API client / fetch 層

- `/auth/users/*` を呼んでいる箇所がないか
- admin ユーザ一覧・更新・削除が `/auth/admin/users*` を向いているか
- register API に `role` を渡して admin 作成しようとしていないか

### UI / route guard

- admin 画面の表示判定が `role` ベースになっているか
- `is_superuser` を見て admin UI を出していないか
- 一般登録画面に role selector が残っていないか

### 型定義

最低限必要な型:

```ts
export interface AuthUser {
  id: number;
  email: string;
  role: string;
  display_name: string;
  avatar_url: string | null;
  is_active: boolean;
  is_verified: boolean;
  is_superuser: boolean;
}

export interface AdminUserCreateRequest {
  email: string;
  password: string;
  display_name: string;
  role: string;
  avatar_url?: string | null;
  is_active?: boolean;
}

export interface AdminUserUpdateRequest {
  display_name?: string;
  role?: string;
  is_active?: boolean;
  avatar_url?: string | null;
}
```

## 推奨対応順

1. `/auth/users/*` 呼び出しを grep で洗う
2. admin ユーザ管理画面を `/auth/admin/users*` に揃える
3. admin 判定を `role` ベースへ統一する
4. register 画面から role 指定 UI を外す
5. E2E / integration で一般ユーザと admin の導線を確認する

## 受け入れ確認

- 一般登録から admin を作れない
- admin ログイン時だけ admin ユーザ一覧画面へ入れる
- 一般ユーザでは admin API が `403`
- admin ユーザ作成で `editor` / `support` など任意 role を指定できる
- frontend が `is_superuser` ではなく `role` を見て分岐している

## 補足

- `current_superuser` / `get_current_superuser` は fast-domain から削除済み
- `is_superuser` カラム自体はまだ残っている
- password 変更 API は今後別 issue に切り出す可能性がある
