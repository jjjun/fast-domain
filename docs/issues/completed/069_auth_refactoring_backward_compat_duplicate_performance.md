# Issue: auth リファクタリング — 後方互換残存・重複・パフォーマンス・資料不一致

## ステータス
- **作成日**: 2026-04-18
- **完了日**: 2026-04-18
- **優先度**: 中
- **複雑度**: 中

## 問題説明

auth 機能に対して調査を行い、以下 4 カテゴリの問題を確認した。

---

## 1. 後方互換のために残されている記述

### 1-A: `AuthConfig.backend` フィールドが未使用

**場所**: [`src/fast_domain/auth/config.py`](../../../../src/fast_domain/auth/config.py) L35

```python
backend: str = field(default="jwt")  # "jwt" or "cookie" or "both"
```

`get_auth_backends()` は `enable_bearer` / `enable_cookie` を参照しており、`backend` フィールドは一切読み込まれていない。
`implementation_check.md` の "AuthConfig Fields In Active Use" にも `backend` は記載されていない。
旧設計の名残であり、新規プロジェクトで `config.auth.backend = "cookie"` と設定しても動作に影響しない（混乱を招く）。

### 1-B: `AuthConfig.require_email_verification` / `AuthConfig.enable_rbac` が未使用

**場所**: [`src/fast_domain/auth/config.py`](../../../../src/fast_domain/auth/config.py) L49、L54

```python
enable_rbac: bool = field(default=True)
require_email_verification: bool = field(default=False)
```

両フィールドとも、`backend.py` / `manager.py` / `routes.py` のいずれからも参照されていない。
`implementation_check.md` の "Fields In Active Use" にも含まれていない。

### 1-C: `user.is_superuser = False` の強制設定

**場所**: [`src/fast_domain/auth/api/routes.py`](../../../../src/fast_domain/auth/api/routes.py) L197、L285

`admin_create_user` と `admin_update_user` のどちらも `user.is_superuser = False` を明示的にセットしている。
Issue #057 の方針として「is_superuser は DB / FastAPI Users 互換のためカラムとして残す」とされているが、毎回 False に上書きしている理由が明示されておらず、将来の読み手に意図が伝わりにくい。
コメントで意図を明記するか、`User` モデル側でデフォルトを保証する設計に整理する必要がある。

---

## 2. 重複した記述

### 2-A: `MeResponse` と `ManagedUserRead` の構造重複

**場所**: [`src/fast_domain/auth/schemas.py`](../../../../src/fast_domain/auth/schemas.py)

フィールド比較:

| フィールド    | MeResponse | ManagedUserRead |
|-------------|-----------|----------------|
| id          | ✓         | ✓              |
| email       | ✓         | ✓              |
| role        | ✓         | ✓              |
| display_name| ✓         | ✓              |
| avatar_url  | ✓         | ✓              |
| is_active   | ✓         | ✓              |

フィールドは完全に一致している。スキーマとしての意味論的な違いはあるが、片方を廃止するか継承で共通化することを検討できる。

また `/me` エンドポイントは `ManagedUserRead` を使わず手動 `MeResponse(...)` で構築している。`model_validate` を使えるシンプルな設計に変更できる。

### 2-B: `ProfileResponse` の一部重複

**場所**: [`src/fast_domain/auth/schemas.py`](../../../../src/fast_domain/auth/schemas.py)

`ProfileResponse` (id, email, display_name, avatar_url) は `MeResponse` / `ManagedUserRead` のサブセット。
`/profile` の PATCH レスポンスに is_active / role が不要な理由は理解できるが、スキーマ数が増えるほど管理コストが高まる。

### 2-C: `avatar_url` 正規化ロジックの重複

**場所**:

- [`src/fast_domain/auth/manager.py`](../../../../src/fast_domain/auth/manager.py) L82
- [`src/fast_domain/auth/api/routes.py`](../../../../src/fast_domain/auth/api/routes.py) L201、L281、L357

```python
avatar_url.strip() if isinstance(avatar_url, str) and avatar_url.strip() else None
```

同一パターンが 4 箇所に分散している。`manager.py` の `normalize_display_name` に倣って `normalize_avatar_url()` として集約すべきである。

### 2-D: `try/except ImportError` for config パターンの繰り返し

**場所**: `backend.py` の `get_jwt_strategy()` / `get_bearer_transport()` / `get_cookie_transport()` / `get_auth_backends()` 計 4 関数、`manager.py` の `get_password_helper()` / `get_user_manager()`

`try: from fast_domain.config import config ... except ImportError: ...` のパターンが多数重複している。
auth が有効になっている前提であれば config は常に存在するため、フォールバックは実質テスト時のみ有効。

### 2-E: `_normalize_role` が `routes.py` にローカル定義

**場所**: [`src/fast_domain/auth/api/routes.py`](../../../../src/fast_domain/auth/api/routes.py)

`normalize_display_name` は `manager.py` で定義されてインポートされているが、`_normalize_role` は `routes.py` 内にプライベート関数として定義されている。正規化ロジックの責務が分散している。

---

## 3. パフォーマンスが低下する箇所

### 3-A: `admin_list_users` にページネーションがない

**場所**: [`src/fast_domain/auth/api/routes.py`](../../../../src/fast_domain/auth/api/routes.py)

```python
result = await session.execute(select(User).order_by(User.id.asc()))
users = result.scalars().all()
```

全件取得。ユーザー数が増加すると DB / メモリ両面でスケールしない。
`limit` / `offset` か cursor-based pagination の導入が望ましい。

### 3-B: `time.perf_counter()` による手動フェーズ計測ログが production code に残存

**場所**: [`src/fast_domain/auth/api/routes.py`](../../../../src/fast_domain/auth/api/routes.py) — `admin_list_users`

```python
total_start = time.perf_counter()
db_query_start = time.perf_counter()
...
logger.info("endpoint=/auth/admin/users phase=db_query elapsed_ms=%.2f rows=%s", ...)
logger.info("endpoint=/auth/admin/users phase=serialize elapsed_ms=%.2f rows=%s", ...)
logger.info("endpoint=/auth/admin/users phase=total elapsed_ms=%.2f rows=%s", ...)
```

Issue #061 系の調査で追加されたと思われる手動計測ログ。`admin_list_users` のみに存在し、他のエンドポイントとの一貫性がない。
通常運用で INFO ログに毎リクエスト計測値が流れることになる。
middleware レベルの計測に統一するか、DEBUG レベルに変更するか、削除かを判断する。

### 3-C: `get_password_helper()` が毎リクエスト `CryptContext` を生成

**場所**: [`src/fast_domain/auth/manager.py`](../../../../src/fast_domain/auth/manager.py) L31〜40

`get_user_manager` は FastAPI の dependency として毎リクエスト呼ばれる。その中で `get_password_helper()` が毎回 `CryptContext` を生成している。
`CryptContext` のインスタンス生成コストは argon2 スキームで無視できない可能性がある。モジュールレベルキャッシュ（`lru_cache` or グローバル変数）で解決できる。

### 3-D: `create_admin_user` の `_create_user_in_session` が Legacy Query API を使用

**場所**: [`src/fast_domain/auth/scripts/create_admin.py`](../../../../src/fast_domain/auth/scripts/create_admin.py) L63

```python
existing_user = session.query(User).filter(User.email == email).first()
```

SQLAlchemy 2.x 推奨の `select()` スタイルではなく、1.x レガシー API を使用している。
sync session のため動作はするが、コードベスの他部分とスタイルが不一致。

---

## 4. 資料として不一致の箇所

### 4-A: `AuthConfig.backend` がドキュメントに記載されているが実装と乖離

**場所**:
- [`src/fast_domain/auth/config.py`](../../../../src/fast_domain/auth/config.py) — docstring および L16、L35
- [`docs/guides/auth/README.md`](../../../../docs/guides/auth/README.md) — Bearer And Cookie セクション

`config.py` の docstring には `backend: 認証バックエンド（"jwt", "cookie", "both"）` とあるが、README のサンプルコードでは `enable_bearer` / `enable_cookie` を使うよう案内されている。内部整合性がない。

### 4-B: `require_email_verification` / `enable_rbac` が `implementation_check.md` の "Fields In Active Use" に記載されていないが `config.py` のドキュメントには存在する

**場所**:
- [`src/fast_domain/auth/config.py`](../../../../src/fast_domain/auth/config.py) L19、L20
- [`docs/guides/auth/implementation_check.md`](../../../../docs/guides/auth/implementation_check.md)

フィールドが実装で使われていないのであれば、`config.py` の docstring から削除すべきか、将来用として明示的に「未実装」と記すべきか整理が必要。

### 4-C: `get_current_verified_user` が dependencies.py で公開されているがガイドに記載なし

**場所**: [`src/fast_domain/auth/dependencies.py`](../../../../src/fast_domain/auth/dependencies.py) L24

```python
get_current_verified_user = current_verified_user
```

`docs/guides/auth/README.md` の Dependencies セクションには `get_current_verified_user` が記載されていない。
実際のルートでも使われていない（メール認証が未実装のため）。
ガイドへの追記か、実装から削除するかを決める必要がある。

### 4-D: `get_current_user`（non-active）が dependencies.py で公開されているがガイドに記載なし

**場所**: [`src/fast_domain/auth/dependencies.py`](../../../../src/fast_domain/auth/dependencies.py) L22

```python
get_current_user = current_user
```

`get_current_active_user` があれば通常の用途では十分なため、`get_current_user`（active チェックなし）の用途が不明確。
ガイドの Dependencies セクションに記載がなく、将来の利用者が使って良いものかが分からない。

### 4-E: `UserUpdate` スキーマが `__init__.py` に記載されているが routes.py から未使用

**場所**:
- [`src/fast_domain/auth/schemas.py`](../../../../src/fast_domain/auth/schemas.py) L216
- [`src/fast_domain/auth/__init__.py`](../../../../src/fast_domain/auth/__init__.py) L15

`UserUpdate` は `BaseUserUpdate` を継承しており、FastAPI Users の内部ルーター向けに設計されているが、fast-domain の routes.py では `AdminUserUpdate` が使用されている。
現在の実装で `UserUpdate` を参照している箇所がなければ、`__init__.py` のサンプルコードも含めて整理が必要。

---

## 実装計画

優先度順:

1. **削除**: `AuthConfig.backend` フィールド、`enable_rbac`、`require_email_verification` を削除（または明示的に未実装とマーク）
2. **整理**: `is_superuser = False` 強制設定にコメント追加（Issue #057 の方針を参照）
3. **共通化**: `normalize_avatar_url()` を `manager.py` に追加し、重複箇所を置き換える
4. **ログ整理**: `admin_list_users` の手動フェーズ計測ログを DEBUG 化または削除
5. **パフォーマンス**: `admin_list_users` にページネーション追加（limit/offset）
6. **キャッシュ**: `get_password_helper()` に `lru_cache` 適用またはモジュールレベル初期化
7. **legacy API 修正**: `create_admin_user` の `session.query()` を `select()` スタイルへ変更
8. **ドキュメント**: `implementation_check.md` の "Fields In Active Use" と `config.py` docstring を一致させる
9. **ドキュメント**: README の Dependencies セクションに `get_current_verified_user` の扱いを明示
10. **スキーマ整理**: `UserUpdate` / `MeResponse` / `ManagedUserRead` の重複・利用先を整理

## 完了基準

- 削除したフィールドに対応するテストが更新されている
- `normalize_avatar_url()` が `manager.py` に追加され、全 4 箇所から呼ばれる
- `admin_list_users` の手動計測ログが削除またはリファクタリングされている
- `implementation_check.md` の "Fields In Active Use" が現行コードと 1:1 で一致している
- `docs/guides/auth/README.md` の Dependencies セクションが現行 dependencies.py と一致している

## 関連ドキュメント

- [Authentication Guide](../../../../docs/guides/auth/README.md)
- [Implementation Check](../../../../docs/guides/auth/implementation_check.md)
- [Issue #042 auth ドキュメント整合性確認](../completed/042_auth_documentation_alignment_and_refactor_scope.md)
- [Issue #057 auth admin user management](../completed/057_auth_admin_user_management.md)
- [Issue #061 dashboard concurrent api latency](../completed/061_dashboard_concurrent_api_latency_and_phase_instrumentation.md)
