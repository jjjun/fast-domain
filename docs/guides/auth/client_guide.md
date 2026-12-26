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
- `POST /auth/logout-all`（全端末の access token を revoke）
- `GET /auth/csrf`（cookie 認証時のみ。[CSRF](#csrf-cookie-認証) を参照）
- `POST /auth/register`（`config.auth.allow_user_registration=True` の場合のみ
  マウント。既定値は `False`）
- `GET /auth/me`
- `PATCH /auth/profile`

`POST /auth/logout` は client の auth / CSRF cookie を消すだけで、access token は
revoke しません。`POST /auth/logout-all` は認証が必要で、その user の全端末の
access token（呼び出しに使った token を含む）を revoke します。実行後は再 login が
必要です。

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

`POST /auth/register` は `config.auth.allow_user_registration=True` の場合のみ
マウントされます（既定値は `False`）。一般ユーザ用です。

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
  省略時は全テナントを返します。`limit`（既定 100、最大 1000）と `offset`
  （既定 0）でページングできます
- `DELETE /auth/admin/users/{user_id}` は成功時 `204`（body なし）を返します。
  自分自身を削除しようとすると `400 ADMIN_SELF_DELETE_NOT_ALLOWED` になります

## テナント別マウント

複数テナントを配信する場合、既定マウント (`/auth`, cookie 名 `access_token`)
に加えて `config.auth.tenant_mounts` で追加マウントを構成できます。各マウント
は独自の login/logout/logout-all/csrf/me/profile パスと cookie 名を持ちます。register は
そのマウントで登録が許可されている場合に限りマウントされます（既定マウントの
`config.auth.allow_user_registration` は `False`。既定のパスと cookie 名は
`{base_path}/login` などと `{tenant}_access_token` / `{tenant}_csrf_token`）。
client 側は接続先テナントのマウントに応じて
login エンドポイントと cookie 名を切り替える必要があります。詳細は
[Tenants guide](./tenants.md) を参照してください。

## CSRF (Cookie 認証)

fast-domain の auth cookie を付けたブラウザから状態変更リクエスト
（`POST` / `PATCH` / `PUT` / `DELETE`）を送るときは、次の 2 つが必要です。
`GET` などの safe method は対象外です。auth cookie を持たないリクエストにも
この 2 つは要りません。ただし login のリクエストは、auth cookie が無くても
origin が検証されます（[login 時の origin 検証](#login-時の-origin-検証) を参照）。
`Authorization` ヘッダーの有無は判定に影響しないため、cookie と Bearer token
の両方を持つ client も CSRF token を送ってください。

- 信頼できる `Origin`（無ければ `Referer`）。server の
  `config.auth.csrf_trusted_origins` に登録した origin だけが許可されます。
  未設定のときは API 自身の origin だけです
- `X-CSRF-Token` ヘッダー。値は `POST /auth/login` のレスポンス body の
  `csrf_token` です。cookie 認証を有効にして `configure_middleware()` を使う場合、
  `X-CSRF-Token` は CORS の公開ヘッダーに含まれるため、別 origin のページからも
  状態変更レスポンスのヘッダーを読めます。`csrf_token` cookie は API host 限定の
  host-only cookie なので、別 origin のページから JavaScript で読むことはできません。

流れ:

1. login レスポンスの `csrf_token` を保持する
2. 状態変更リクエストごとに `X-CSRF-Token` ヘッダーへ付ける
3. CSRF 検証を通過した状態変更リクエストは、endpoint が `4xx` を返す場合も
   レスポンスヘッダー `X-CSRF-Token` に置き換え用 token が返ります。成功・失敗に
   かかわらず新しい値を保持し、次のリクエストから使ってください
4. `POST /auth/logout` と `POST /auth/logout-all` も token が必須です。どちらも
   cookie を消すため置き換え用の token は返りません。`/logout` は cookie のみを
   消し、`/logout-all` は全端末の access token を revoke します
5. token の期限切れ（`csrf_token_ttl_seconds`、既定 900 秒）や、ページ再読み込み後に
   token が手元にない場合は、auth cookie を付けて `GET /auth/csrf` から取り直します。
   cookie を付けずに Bearer だけで認証されたリクエストは `400` になります

token が無い、または不正なときと、origin が信頼できないときは
`403`（`CSRF token validation failed` / `CSRF origin validation failed`）です。

```typescript
let csrfToken: string | null = null; // login 後に LoginResponse.csrf_token を入れる

async function apiFetch(path: string, init: RequestInit = {}) {
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    credentials: "include",
    headers: {
      ...init.headers,
      ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {}),
    },
  });
  csrfToken = response.headers.get("X-CSRF-Token") ?? csrfToken;
  return response;
}
```

Next.js API Route が Bearer token だけを付けて代理リクエストする BFF 構成では
auth cookie が付かないため、この CSRF 判定の対象外です。

### login 時の origin 検証

server で cookie 認証と CSRF 保護の両方が有効なとき、`POST /auth/login` と
Google sign-in の endpoint は、認証を行う前にリクエストの origin を検証します。
この検証は、リクエストに auth cookie が付いているかどうかに関係なく行われます。

- `Origin` か `Referer` が付いているリクエストは、その origin が信頼できる origin
  でなければ拒否されます。信頼できる origin は、上の CSRF の説明と同じく
  `config.auth.csrf_trusted_origins` に登録した origin で、未設定のときは API 自身の
  origin だけです
- `Sec-Fetch-Site: cross-site` が付いているリクエストは、信頼できる `Origin` か
  `Referer` が付いていなければ拒否されます
- `Origin`、`Referer`、`Sec-Fetch-Site: cross-site` のどれも付いていないリクエストは、
  この検証を通過します。ブラウザ以外の client が送るリクエストがこれに当たります

拒否されたときのレスポンスは `403` で、`detail` は `CSRF origin validation failed`
です。このレスポンスは email と password を照合する前に返るので、失敗した login
としては数えられません。

BFF が login を代理するときに、ブラウザから受け取った `Origin` や `Referer` を
fast-domain へ転送すると、そのリクエストはこの検証の対象になります。転送する場合は、
その origin を `config.auth.csrf_trusted_origins` に登録してください。

auth cookie が残っているブラウザから login し直すリクエストは、ほかの状態変更
リクエストと同じ扱いになり、信頼できる origin に加えて `X-CSRF-Token` も必要です。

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

`POST /auth/login` が login に失敗したときに返す主なレスポンスは、次のとおりです。
BFF や client は status ごとに分岐し、すべてを認証情報の誤りとして扱わないでください。

- `400`（`detail` は `LOGIN_BAD_CREDENTIALS`）: email か password が違うか、
  アカウントが無効になっています。どれに当たるのかはレスポンスからは分かりません
- `403`（`detail` は `CSRF origin validation failed`）: origin の検証で拒否されました
  （[login 時の origin 検証](#login-時の-origin-検証) を参照）。auth cookie が残っている
  ブラウザからの login では、`X-CSRF-Token` が無いか不正なときにも `403`
  （`detail` は `CSRF token validation failed`）になります
- `429`: login の rate limit に達しました。待ち時間の秒数が `Retry-After` ヘッダーと
  body の `retry_after` に入ります
  （[Login Rate Limit Handling](#login-rate-limit-handling) を参照）
- `422`: form の内容が不正です（`username` や `password` が無いなど）
- `404`: 接続先のマウントで password login が無効になっています
  （server の `allow_password_login=False`）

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

  if (response.status === 400) {
    // LOGIN_BAD_CREDENTIALS: email か password が違うか、アカウントが無効になっている
    return NextResponse.json({ error: "Invalid credentials" }, { status: 401 });
  }

  if (response.status === 403) {
    // origin の検証で拒否された（detail は "CSRF origin validation failed"）
    return NextResponse.json({ error: "Origin not allowed" }, { status: 403 });
  }

  if (response.status === 429) {
    // rate limit に達した。status と待ち時間をそのまま client へ返す
    const limited = await response.json().catch(() => ({}));
    const retryAfter =
      Number(response.headers.get("retry-after")) ||
      (typeof limited.retry_after === "number" ? limited.retry_after : undefined);

    return NextResponse.json(
      {
        error: limited.detail ?? "Too many login attempts. Please try again later.",
        retry_after: retryAfter,
      },
      {
        status: 429,
        headers: retryAfter ? { "Retry-After": String(retryAfter) } : undefined,
      },
    );
  }

  if (!response.ok) {
    // 上のどれにも当たらないレスポンス（422 や 404 など）
    return NextResponse.json({ error: "Login failed" }, { status: 502 });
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

The `429` branch of the Login API Route above is the suggested BFF handling.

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
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in: number | null;
  expires_at: string | null;
  csrf_token: string | null; // cookie 認証が有効なときのみ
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

Last updated: 2026-12-26
