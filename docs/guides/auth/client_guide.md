# Client Authentication Guide

fast-domain を Next.js + TypeScript から利用する際の認証・認可連携ガイドです。

## 前提

- 認証は FastAPI Users ベースです
- 認可は fast-domain の `role` ベースです
- 公開登録は一般ユーザ専用です
- admin 向けユーザ管理は `/auth/admin/users*` を使います

## 主な endpoint

- `POST /auth/login`
- `POST /auth/logout`
- `POST /auth/register`
- `GET /auth/me`
- `PATCH /auth/profile`

admin 用:

- `POST /auth/admin/users`
- `GET /auth/admin/users`
- `PATCH /auth/admin/users/{user_id}`
- `DELETE /auth/admin/users/{user_id}`

## メールアドレス

`email` は大文字小文字を区別しません。server は登録・ログイン時に小文字化
して保存・比較するため、`Foo@Example.com` で登録しても `foo@example.com`
としてログインできます。

## 公開 register

`POST /auth/register` は一般ユーザ用です。

- client から `role` を送る前提にしない
- server 側で `config.auth.default_user_role` に正規化される
- admin / editor / support などの業務ロール付与には使わない

## admin 管理 API

`POST /auth/admin/users` は admin 専用です。

初期スコープの入力項目:

- `email`
- `password`
- `display_name`
- `role`
- `tenant`（必須。省略すると 422）
- `avatar_url` optional
- `bio` optional
- `is_active` optional

補足:

- `is_superuser` は入力しません
- `email` と `password` の更新は初期スコープ外です
- `tenant` はアカウント作成後に変更できません。`PATCH /auth/admin/users/{user_id}` に
  `tenant` を含めると 422 になります
- `GET /auth/admin/users` は任意の `tenant` クエリパラメータでフィルタできます。
  省略時は全テナントを返します

## テナント別マウント

複数テナントを配信する場合、既定マウント (`/auth`, cookie 名 `access_token`)
に加えて `config.auth.tenant_mounts` で追加マウントを構成できます。各マウント
は独自の login/logout/csrf/register/me/profile パスと cookie 名を持ちます
（既定は `{base_path}/login` などと `{tenant}_access_token` /
`{tenant}_csrf_token`）。client 側は接続先テナントのマウントに応じて
login エンドポイントと cookie 名を切り替える必要があります。詳細は
[Tenants guide](./tenants.md) を参照してください。

## Next.js 連携例

### Cookie 連携の選択肢

fast-domain は `config.auth.enable_cookie=True` の場合、`POST /auth/login`
レスポンスに fast-domain の auth cookie を設定します。ブラウザから
fast-domain API を直接呼び、`/media/assets/{id}` も直接表示する構成では、
この cookie backend を使うのが最も単純です。

Next.js API Route で login を proxy し、返ってきた bearer token を Next.js 側の
`HTTPOnly Cookie` に保存する構成は BFF pattern です。この場合、ブラウザは
Next.js の cookie を持ち、Next.js API Route が fast-domain へ Bearer token を
付けて代理リクエストします。

推奨:

- fast-domain API をブラウザから直接呼ぶ: fast-domain cookie backend を使う
- Next.js API Route 経由に統一する: BFF cookie を使い、fast-domain へは server-side Bearer で接続する
- 同じ画面で両方の cookie を混在させる場合は、cookie 名・logout・media delivery の責務を明示的に分ける

### Login API Route

```typescript
// app/api/auth/login/route.ts
import { NextRequest, NextResponse } from "next/server";

const API_URL = process.env.FAST_DOMAIN_API_URL || "http://localhost:8110";

export async function POST(request: NextRequest) {
  const { email, password } = await request.json();

  const formData = new URLSearchParams();
  formData.append("username", email);
  formData.append("password", password);

  const response = await fetch(`${API_URL}/auth/login`, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: formData,
  });

  if (!response.ok) {
    return NextResponse.json({ error: "Invalid credentials" }, { status: 401 });
  }

  const data = await response.json();
  const res = NextResponse.json({ success: true });
  const maxAge =
    typeof data.expires_in === "number" && data.expires_in > 0
      ? data.expires_in
      : 1800;

  res.cookies.set("access_token", data.access_token, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    maxAge,
    path: "/",
  });

  return res;
}
```

### Login Rate Limit Handling

When fast-domain login rate limiting is enabled, `POST /auth/login` can return
HTTP `429`. Client and BFF layers should preserve the status and retry metadata
instead of mapping it to a generic `500` or invalid-credentials-only response.

Relevant upstream response fields:

- status: `429`
- header: `Retry-After`
- JSON body: `detail`, `retry_after`

Suggested BFF handling:

```typescript
if (response.status === 429) {
  const data = await response.json().catch(() => ({}));
  const retryAfter =
    Number(response.headers.get("retry-after")) ||
    (typeof data.retry_after === "number" ? data.retry_after : undefined);

  return NextResponse.json(
    {
      error: data.detail ?? "Too many login attempts. Please try again later.",
      retry_after: retryAfter,
    },
    {
      status: 429,
      headers: retryAfter ? { "Retry-After": String(retryAfter) } : undefined,
    },
  );
}
```

### Current User API Route

```typescript
// app/api/auth/me/route.ts
import { NextRequest, NextResponse } from "next/server";

const API_URL = process.env.FAST_DOMAIN_API_URL || "http://localhost:8110";

export async function GET(request: NextRequest) {
  const token = request.cookies.get("access_token")?.value;

  if (!token) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const response = await fetch(`${API_URL}/auth/me`, {
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  if (!response.ok) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  return NextResponse.json(await response.json());
}
```

### Admin User List API Route

```typescript
// app/api/admin/users/route.ts
import { NextRequest, NextResponse } from "next/server";

const API_URL = process.env.FAST_DOMAIN_API_URL || "http://localhost:8110";

export async function GET(request: NextRequest) {
  const token = request.cookies.get("access_token")?.value;

  if (!token) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const response = await fetch(`${API_URL}/auth/admin/users`, {
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  const data = await response.json();
  return NextResponse.json(data, { status: response.status });
}
```

### Admin User Create API Route

```typescript
// app/api/admin/users/route.ts
import { NextRequest, NextResponse } from "next/server";

const API_URL = process.env.FAST_DOMAIN_API_URL || "http://localhost:8110";

export async function POST(request: NextRequest) {
  const token = request.cookies.get("access_token")?.value;

  if (!token) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const body = await request.json();

  const response = await fetch(`${API_URL}/auth/admin/users`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });

  const data = await response.json();
  return NextResponse.json(data, { status: response.status });
}
```

## 型定義例

```typescript
export interface AuthUser {
  id: number;
  tenant: string;
  email: string;
  role: string;
  display_name: string;
  avatar_url: string | null;
  bio: string | null;
  is_active: boolean;
  is_verified: boolean;
  is_superuser: boolean;
}

export interface RegisterRequest {
  email: string;
  password: string;
  display_name: string;
  avatar_url?: string | null;
  bio?: string | null;
}

export interface AdminUserCreateRequest {
  email: string;
  password: string;
  display_name: string;
  role: string;
  tenant: string;
  avatar_url?: string | null;
  bio?: string | null;
  is_active?: boolean;
}

export interface AdminUserUpdateRequest {
  display_name?: string;
  role?: string;
  is_active?: boolean;
  avatar_url?: string | null;
  bio?: string | null;
}
```

## セキュリティメモ

- ブラウザ保持には `HTTPOnly Cookie` を優先する
- Bearer token を `localStorage` に置かない
- admin 画面は `/auth/me` の `role` を見て制御する
- `is_superuser` を front 側の権限制御基準にしない

## 関連ドキュメント

- [Authentication Guide](./README.md)
- [Tenants](./tenants.md)
- [Default User Creation](./default_user_creation.md)
- [Testing Guide](../testing/README.md)

Last updated: 2026-09-05
