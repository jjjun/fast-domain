# クライアント側認証ガイド（Next.js + TypeScript）

fast-domain API サーバを Next.js + TypeScript のクライアントアプリケーションから利用する方法を解説します。

## 目次

- [認証フロー概要](#認証フロー概要)
- [実装パターン](#実装パターン)
- [セキュリティベストプラクティス](#セキュリティベストプラクティス)
- [完全な実装例](#完全な実装例)
- [トラブルシューティング](#トラブルシューティング)

## 認証フロー概要

```
┌─────────────┐         ┌─────────────┐         ┌─────────────┐
│   Browser   │         │  Next.js    │         │ fast-domain │
│  (Client)   │         │ API Routes  │         │ API Server  │
└──────┬──────┘         └──────┬──────┘         └──────┬──────┘
       │                       │                       │
       │  1. POST /api/login   │                       │
       ├──────────────────────>│                       │
       │                       │  2. POST /auth/login  │
       │                       ├──────────────────────>│
       │                       │                       │
       │                       │  3. access_token      │
       │                       │<──────────────────────┤
       │  4. Set Cookie        │                       │
       │<──────────────────────┤                       │
       │                       │                       │
       │  5. GET /api/users    │                       │
       ├──────────────────────>│                       │
       │  (with Cookie)        │  6. GET /users        │
       │                       ├──────────────────────>│
       │                       │  (with Bearer token)  │
       │                       │                       │
       │                       │  7. User data         │
       │  8. User data         │<──────────────────────┤
       │<──────────────────────┤                       │
```

### フローの説明

1. **ユーザーがログインフォームを送信**
2. **Next.js API Routes が fast-domain にプロキシ**
3. **fast-domain が JWT トークンを返す**
4. **Next.js が HTTPOnly Cookie にトークンを保存**
5. **以降のリクエストは Cookie を自動送信**
6. **API Routes がトークンを Bearer に変換**
7. **fast-domain がデータを返す**

### エンドポイントパスについて

fast-domain の認証エンドポイントは `config.auth.base_path` で設定できます：

```python
# デフォルト
config.auth.base_path = "/auth"  # → /auth/login, /auth/register, /auth/me

# カスタマイズ
config.auth.base_path = "/api/v1/auth"  # → /api/v1/auth/login, etc.
```

**このガイドでは** デフォルトの `/auth` を使用しています。カスタマイズしている場合は、すべての `/auth` を置き換えてください。

## 実装パターン

### パターン1: API Routes プロキシ（推奨）⭐

セキュアで保守しやすい推奨パターンです。

```typescript
// app/api/auth/login/route.ts
import { NextRequest, NextResponse } from 'next/server';

export async function POST(request: NextRequest) {
  const { email, password } = await request.json();

  // fast-domain の /auth/login に OAuth2 形式でリクエスト
  const formData = new URLSearchParams();
  formData.append('username', email);  // OAuth2 では "username" を使用
  formData.append('password', password);

  const response = await fetch('http://localhost:8110/auth/login', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-www-form-urlencoded',
    },
    body: formData,
  });

  if (!response.ok) {
    return NextResponse.json(
      { error: 'Invalid credentials' },
      { status: 401 }
    );
  }

  const data = await response.json();
  // { access_token: "eyJ...", token_type: "bearer" }
  
  // トークンを HTTPOnly Cookie に保存
  const res = NextResponse.json({ success: true });
  res.cookies.set('access_token', data.access_token, {
    httpOnly: true,     // JavaScript からアクセス不可（XSS 対策）
    secure: process.env.NODE_ENV === 'production',  // HTTPS のみ
    sameSite: 'strict', // CSRF 対策
    maxAge: 1800,       // 30分（fast-domain の設定に合わせる）
    path: '/',
  });

  return res;
}
```

```typescript
// app/api/auth/logout/route.ts
import { NextRequest, NextResponse } from 'next/server';

export async function POST(request: NextRequest) {
  const res = NextResponse.json({ success: true });
  
  // Cookie を削除
  res.cookies.delete('access_token');
  
  return res;
}
```

```typescript
// app/api/auth/me/route.ts
import { NextRequest, NextResponse } from 'next/server';

export async function GET(request: NextRequest) {
  const token = request.cookies.get('access_token')?.value;

  if (!token) {
    return NextResponse.json(
      { error: 'Unauthorized' },
      { status: 401 }
    );
  }

  const response = await fetch('http://localhost:8110/auth/me', {
    headers: {
      'Authorization': `Bearer ${token}`,
    },
  });

  if (!response.ok) {
    return NextResponse.json(
      { error: 'Unauthorized' },
      { status: 401 }
    );
  }

  const data = await response.json();
  return NextResponse.json(data);
}
```

```typescript
// app/api/users/route.ts
import { NextRequest, NextResponse } from 'next/server';

const API_URL = process.env.FAST_DOMAIN_API_URL || 'http://localhost:8110';

export async function GET(request: NextRequest) {
  const token = request.cookies.get('access_token')?.value;

  if (!token) {
    return NextResponse.json(
      { error: 'Unauthorized' },
      { status: 401 }
    );
  }

  const response = await fetch(`${API_URL}/users`, {
    headers: {
      'Authorization': `Bearer ${token}`,
    },
  });

  const data = await response.json();
  return NextResponse.json(data);
}

export async function POST(request: NextRequest) {
  const token = request.cookies.get('access_token')?.value;

  if (!token) {
    return NextResponse.json(
      { error: 'Unauthorized' },
      { status: 401 }
    );
  }

  const body = await request.json();

  const response = await fetch(`${API_URL}/users`, {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
  });

  const data = await response.json();
  return NextResponse.json(data, { status: response.status });
}
```

### パターン2: Server Components（Next.js 13+）

```typescript
// app/users/page.tsx
import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';

async function getUsers() {
  const cookieStore = await cookies();
  const token = cookieStore.get('access_token')?.value;

  if (!token) {
    redirect('/login');
  }

  const response = await fetch('http://localhost:8110/users', {
    headers: {
      'Authorization': `Bearer ${token}`,
    },
    cache: 'no-store',  // または 'force-cache' でキャッシュ
  });

  if (!response.ok) {
    redirect('/login');
  }

  return response.json();
}

export default async function UsersPage() {
  const users = await getUsers();

  return (
    <div>
      <h1>Users</h1>
      <ul>
        {users.map((user: any) => (
          <li key={user.id}>{user.email}</li>
        ))}
      </ul>
    </div>
  );
}
```

### パターン3: Client Components

```typescript
// app/components/UserList.tsx
'use client';

import { useEffect, useState } from 'react';

interface User {
  id: number;
  email: string;
  role: string;
}

export function UserList() {
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function loadUsers() {
      try {
        // Next.js API Routes 経由（推奨）
        const response = await fetch('/api/users');
        
        if (!response.ok) {
          throw new Error('Failed to load users');
        }
        
        const data = await response.json();
        setUsers(data);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Unknown error');
      } finally {
        setLoading(false);
      }
    }
    
    loadUsers();
  }, []);

  if (loading) return <div>Loading...</div>;
  if (error) return <div>Error: {error}</div>;

  return (
    <ul>
      {users.map(user => (
        <li key={user.id}>
          {user.email} ({user.role})
        </li>
      ))}
    </ul>
  );
}
```

## セキュリティベストプラクティス

### 1. HTTPOnly Cookie を使用

```typescript
// ✅ Good: JavaScript からアクセス不可
res.cookies.set('access_token', token, {
  httpOnly: true,   // XSS 攻撃からトークンを守る
  secure: true,     // HTTPS のみ
  sameSite: 'strict',
});

// ❌ Bad: localStorage（XSS に脆弱）
localStorage.setItem('access_token', token);
```

### 2. CORS 設定（fast-domain 側）

```python
# src/fast_domain/__init__.py
DEFAULT_CORS_ORIGINS = [
    "http://localhost:3000",      # 開発環境
    "http://127.0.0.1:3000",
    "https://yourdomain.com",     # 本番環境
]
```

### 3. 環境変数で API URL を管理

```bash
# .env.local（開発環境）
FAST_DOMAIN_API_URL=http://localhost:8110

# .env.production（本番環境）
FAST_DOMAIN_API_URL=https://api.yourdomain.com
```

```typescript
// app/lib/config.ts
export const API_URL = process.env.FAST_DOMAIN_API_URL || 'http://localhost:8110';
```

### 4. トークン有効期限の管理

```typescript
// app/middleware.ts
import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

export async function middleware(request: NextRequest) {
  const token = request.cookies.get('access_token')?.value;

  // 認証が必要なページ
  const protectedPaths = ['/dashboard', '/users', '/settings'];
  const isProtectedPath = protectedPaths.some(path => 
    request.nextUrl.pathname.startsWith(path)
  );

  if (isProtectedPath && !token) {
    return NextResponse.redirect(new URL('/login', request.url));
  }

  // トークンの有効性を確認（オプション）
  if (token) {
    try {
      const response = await fetch(`${API_URL}/auth/me`, {
        headers: { 'Authorization': `Bearer ${token}` },
      });

      if (!response.ok) {
        // トークンが無効な場合、Cookie を削除してログインへ
        const res = NextResponse.redirect(new URL('/login', request.url));
        res.cookies.delete('access_token');
        return res;
      }
    } catch (error) {
      // ネットワークエラー時はスルー（オフライン対応）
    }
  }

  return NextResponse.next();
}

export const config = {
  matcher: ['/dashboard/:path*', '/users/:path*', '/settings/:path*'],
};
```

## 完全な実装例

### API Client ライブラリ

```typescript
// app/lib/api-client.ts
const API_URL = process.env.FAST_DOMAIN_API_URL || 'http://localhost:8110';

export class ApiClient {
  /**
   * ログイン
   */
  static async login(email: string, password: string): Promise<void> {
    const response = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });

    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.error || 'Login failed');
    }
  }

  /**
   * ログアウト
   */
  static async logout(): Promise<void> {
    await fetch('/api/auth/logout', {
      method: 'POST',
    });
  }

  /**
   * 現在のユーザーを取得
   */
  static async getCurrentUser() {
    const response = await fetch('/api/auth/me');
    
    if (!response.ok) {
      return null;
    }
    
    return response.json();
  }

  /**
   * リソース取得（GET）
   */
  static async get<T>(endpoint: string): Promise<T> {
    const response = await fetch(`/api${endpoint}`);
    
    if (!response.ok) {
      throw new Error(`Failed to fetch ${endpoint}`);
    }
    
    return response.json();
  }

  /**
   * リソース作成（POST）
   */
  static async post<T>(endpoint: string, data: any): Promise<T> {
    const response = await fetch(`/api${endpoint}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    
    if (!response.ok) {
      throw new Error(`Failed to create resource at ${endpoint}`);
    }
    
    return response.json();
  }

  /**
   * リソース更新（PUT）
   */
  static async put<T>(endpoint: string, data: any): Promise<T> {
    const response = await fetch(`/api${endpoint}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    
    if (!response.ok) {
      throw new Error(`Failed to update resource at ${endpoint}`);
    }
    
    return response.json();
  }

  /**
   * リソース削除（DELETE）
   */
  static async delete(endpoint: string): Promise<void> {
    const response = await fetch(`/api${endpoint}`, {
      method: 'DELETE',
    });
    
    if (!response.ok) {
      throw new Error(`Failed to delete resource at ${endpoint}`);
    }
  }
}
```

### 型定義

```typescript
// app/types/auth.ts
export interface User {
  id: number;
  email: string;
  role: 'admin' | 'user' | 'guest';
  display_name: string;
  avatar_url: string | null;
  is_active: boolean;
  is_verified: boolean;
  is_superuser: boolean;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface RegisterRequest {
  email: string;
  password: string;
  display_name: string;
  avatar_url?: string | null;
  role?: string;
}

export interface ProfileUpdateRequest {
  display_name?: string;
  avatar_url?: string | null;
}
```

### ログインページ

```typescript
// app/login/page.tsx
'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { ApiClient } from '@/lib/api-client';

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      await ApiClient.login(email, password);
      router.push('/dashboard');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Login failed');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center">
      <form onSubmit={handleSubmit} className="w-full max-w-md space-y-4">
        <h1 className="text-2xl font-bold">Login</h1>
        
        {error && (
          <div className="bg-red-100 border border-red-400 text-red-700 px-4 py-3 rounded">
            {error}
          </div>
        )}

        <div>
          <label className="block text-sm font-medium mb-1">
            Email
          </label>
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            className="w-full px-3 py-2 border rounded"
          />
        </div>

        <div>
          <label className="block text-sm font-medium mb-1">
            Password
          </label>
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            className="w-full px-3 py-2 border rounded"
          />
        </div>

        <button
          type="submit"
          disabled={loading}
          className="w-full bg-blue-500 text-white py-2 rounded hover:bg-blue-600 disabled:opacity-50"
        >
          {loading ? 'Logging in...' : 'Login'}
        </button>
      </form>
    </div>
  );
}
```

### 認証コンテキスト（オプション）

```typescript
// app/contexts/AuthContext.tsx
'use client';

import { createContext, useContext, useEffect, useState, ReactNode } from 'react';
import { ApiClient } from '@/lib/api-client';
import { User } from '@/types/auth';

interface AuthContextType {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  async function refreshUser() {
    try {
      const userData = await ApiClient.getCurrentUser();
      setUser(userData);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refreshUser();
  }, []);

  async function login(email: string, password: string) {
    await ApiClient.login(email, password);
    await refreshUser();
  }

  async function logout() {
    await ApiClient.logout();
    setUser(null);
  }

  return (
    <AuthContext.Provider value={{ user, loading, login, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
```

```typescript
// app/layout.tsx
import { AuthProvider } from '@/contexts/AuthContext';

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ja">
      <body>
        <AuthProvider>
          {children}
        </AuthProvider>
      </body>
    </html>
  );
}
```

```typescript
// app/dashboard/page.tsx
'use client';

import { useAuth } from '@/contexts/AuthContext';
import { useRouter } from 'next/navigation';
import { useEffect } from 'react';

export default function DashboardPage() {
  const { user, loading, logout } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !user) {
      router.push('/login');
    }
  }, [user, loading, router]);

  if (loading) {
    return <div>Loading...</div>;
  }

  if (!user) {
    return null;
  }

  return (
    <div>
      <h1>Dashboard</h1>
      <p>Welcome, {user.email}!</p>
      <p>Role: {user.role}</p>
      <button onClick={logout}>Logout</button>
    </div>
  );
}
```

## トラブルシューティング

### CORS エラーが発生する

**エラー:**
```
Access to fetch at 'http://localhost:8110/auth/login' from origin 'http://localhost:3000' has been blocked by CORS policy
```

**解決策:**
fast-domain の CORS 設定を確認してください。

```python
# src/fast_domain/__init__.py
DEFAULT_CORS_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
```

### Cookie が送信されない

**原因:**
- `sameSite` 設定が厳しすぎる
- `secure: true` なのに HTTP で通信

**解決策:**
```typescript
res.cookies.set('access_token', token, {
  httpOnly: true,
  secure: process.env.NODE_ENV === 'production',  // 開発環境では false
  sameSite: 'lax',  // または 'strict'
  path: '/',
});
```

### トークンが期限切れになる

**解決策:**
トークンリフレッシュを実装するか、有効期限を延長します。

```python
# fast-domain config
config.auth_access_token_expire_minutes = 60  # 60分に延長
```

```typescript
// Next.js で自動リフレッシュ
setInterval(async () => {
  await ApiClient.getCurrentUser();  // トークン検証 & 更新
}, 15 * 60 * 1000);  // 15分ごと
```

### API Routes が 404 になる

**原因:**
- ファイル配置が間違っている
- Next.js のバージョンが古い（App Router 未対応）

**解決策:**
```
app/
  api/
    auth/
      login/
        route.ts     ✅ これが正しい
      login.ts       ❌ これは間違い
```

### TypeScript の型エラー

```typescript
// tsconfig.json
{
  "compilerOptions": {
    "strict": true,
    "lib": ["dom", "dom.iterable", "esnext"],
    "types": ["node"]
  }
}
```

## 推奨プロジェクト構造

```
next-app/
├── app/
│   ├── api/                    # API Routes（プロキシ）
│   │   ├── auth/
│   │   │   ├── login/
│   │   │   │   └── route.ts
│   │   │   ├── logout/
│   │   │   │   └── route.ts
│   │   │   └── me/
│   │   │       └── route.ts
│   │   └── users/
│   │       └── route.ts
│   ├── contexts/               # React Context
│   │   └── AuthContext.tsx
│   ├── lib/                    # ライブラリ
│   │   ├── api-client.ts
│   │   └── config.ts
│   ├── types/                  # 型定義
│   │   └── auth.ts
│   ├── login/
│   │   └── page.tsx
│   ├── dashboard/
│   │   └── page.tsx
│   ├── middleware.ts           # 認証チェック
│   └── layout.tsx
├── .env.local                  # 環境変数（開発）
├── .env.production             # 環境変数（本番）
└── next.config.js
```

## 関連ドキュメント

- **[認証ガイド（サーバー側）](./README.md)** - fast-domain の認証機能
- **[デフォルトユーザー作成](./default_user_creation.md)** - 開発用ユーザー
- **[Next.js Documentation](https://nextjs.org/docs)** - Next.js 公式ドキュメント
- **[FastAPI Users](https://fastapi-users.github.io/fastapi-users/)** - FastAPI Users ドキュメント

---

**最終更新:** 2025-12-17
