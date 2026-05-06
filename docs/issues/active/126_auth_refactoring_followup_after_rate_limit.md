# Issue: auth リファクタリング — login rate limit / JWT ops 追加後の残存論点棚卸し

## ステータス

- **作成日**: 2026-05-07
- **優先度**: 中
- **複雑度**: 中

## 背景

`docs/issues/completed/118_auth_refactoring_jwt_ops_followup.md`（#118）で
JWT 運用追加後の重複・デッドコード・構造論点を整理した。その後さらに以下が
追加されている。

- #120 `auth/api/routes/` の endpoint 単位分割
- #121 `DynamicDependency` 撤去（安定 wrapper + signature 同期化）
- #125 `/auth/login` 向け login rate limit contract（`auth/rate_limit.py`）

これらの追加で `src/fast_domain/auth/` 配下に再びリファクタリング候補が観測された。
本 issue は #118 の follow-up として、現行コード（2026-05-07 時点）の棚卸しと
整理範囲を確定する。各論点はサブ PR に分割して進める前提で重要度を付与している。

## 問題説明

### 1. デッドコード / 未使用 API

#### 1.1 `decorators.inject_current_user_dependency` が未使用 (優先度: 中)

[src/fast_domain/auth/decorators.py:85-90](../../../src/fast_domain/auth/decorators.py#L85-L90)
の `inject_current_user_dependency()` は public な top-level helper として残っているが、
`src/`、`tests/`、`docs/` のいずれにも呼び出し元がない（grep 検証済み）。

- `_decorate_with_dependency()` を呼び出すだけの薄い wrapper であり、現行 API では
  `require_role()` が直接 `_decorate_with_dependency()` を使う
- `__init__.py` の Usage docstring にも掲載されておらず、外部公開 contract も曖昧

推奨: `inject_current_user_dependency` を削除する。残すなら guide に「mine-py や
他プロジェクト用の hook である」など用途を明記し、契約を `__all__` で公開する。

#### 1.2 `schemas.LoginRequest` が runtime から未参照 (優先度: 低)

[src/fast_domain/auth/schemas.py:13-35](../../../src/fast_domain/auth/schemas.py#L13-L35)
の `LoginRequest` は `tests/unit_tests/test_auth_schemas.py` でのみ参照されており、
実際の `/auth/login` は `OAuth2PasswordRequestForm` を使う。そのため OpenAPI にも
出ない。

- Test は当該クラスの validator を確認しているだけで、production の挙動を表現していない
- 残すなら、用途（OpenAPI ドキュメントモデル / 型契約）を `schemas.py` の docstring
  と guide に明記する

推奨: `LoginRequest` を削除し、`test_auth_schemas.py` 側の該当 test も併せて削除。
あるいは「OpenAPI に明示的な login schema を出したい」要件があるなら、
`POST /auth/login` の `responses=...` だけでなく request body にも反映する形で
活用する。

#### 1.3 `models.py` の `RepomBase` ImportError fallback (優先度: 低)

[src/fast_domain/auth/models.py:12-17](../../../src/fast_domain/auth/models.py#L12-L17):

```python
try:
    from repom.database import Base as RepomBase
except ImportError:
    from sqlalchemy.ext.declarative import declarative_base
    RepomBase = declarative_base()
```

しかし auth モジュール内では他にも `from repom.database import get_async_db_session`
（manager.py / api/routes/admin.py / api/routes/profile.py）を必須として import して
おり、`repom` 不在では auth 全体が動かない。fallback ブランチは事実上 dead path。

推奨: try/except を外し、`from repom.database import Base as RepomBase` を直接 import。

### 2. パフォーマンス / 正確性

#### 2.1 `InMemoryLoginRateLimitStore` の TTL 切れ entry が再アクセスされない限り消えない (優先度: 高)

[src/fast_domain/auth/rate_limit.py:69-122](../../../src/fast_domain/auth/rate_limit.py#L69-L122):

- `_get_unlocked()` は対象 key にアクセスされた場合のみ expired entry を pop する
- 周期的なスイープ・LRU 上限・最大エントリ数のいずれも無い
- 攻撃者が大量のユニーク IP / email から 1 回ずつ login 失敗を起こすと、
  `_items` が無制限に増え続ける（プロセス再起動まで）
- `login_rate_limit_store` の **default は `"memory"`**（[config.py:86](../../../src/fast_domain/auth/config.py#L86)）
  であり、production opt-in 設定を完全に明示していない downstream では
  本番でも memory store が動く可能性がある
- guide では「memory は test/local 用」と明記されているが、コードレベルでも
  本番劣化を防ぐ仕組みが欲しい

推奨:
- 周期的 sweep（最大エントリ数 N or アクセス時に古い key を間引く）
- もしくは `_items` のサイズに上限を設けて FIFO/LRU で古いものを drop
- production で `"memory"` 選択時に startup warning を出す
- 既定値を `"memory"` ではなく `None` にして「明示しないと rate limit を有効化できない」
  と一緒にする選択肢も検討

#### 2.2 `RedisLoginRateLimitStore.increment` の TTL 設定レース (優先度: 高)

[src/fast_domain/auth/rate_limit.py:146-157](../../../src/fast_domain/auth/rate_limit.py#L146-L157):

```python
async def increment(self, key: str, window_seconds: int) -> LoginRateLimitCounter:
    redis = self._get_redis()
    count = await redis.incr(key)
    retry_after = await redis.ttl(key)
    if count == 1 or retry_after is None or retry_after < 0:
        retry_after = max(1, window_seconds)
        await redis.expire(key, retry_after)
```

- `INCR` と `EXPIRE` が分離されており、初回 INCR 後にプロセスがクラッシュ／再接続が
  途切れたケースで TTL が付かず、key が永続化する（`-1`）
- 並行 worker が両方とも `count == 1` を見ない場合、TTL を絶対に設定しないパスが
  ある（先行 worker は `count == 1` を見るが `expire` 設定前に死ぬと、後続は
  `count >= 2` & `ttl == -1` 分岐に入る）
- 現状の後段ガード `retry_after is None or retry_after < 0` で `expire` を再設定
  しているが、redis-py `ttl` は -2（key 不存在）/-1（TTL 無し）を `int` で返すため
  `None` 判定が機能しない

推奨:
- LUA script または `SET key value EX window NX` + `INCR` の組み合わせで
  原子的に「初回作成時に TTL 設定」を保証する
- もしくは `pipeline()` で `INCR` + `EXPIRE NX` を必ずまとめる
- redis-py の `ttl()` は数値しか返さないので `None` 判定は除去
- backend 切替後に counter リセット用の operator task（`auth.reset-rate-limit`）が
  あると debug しやすい

#### 2.3 backend.py の `_call_dependency` が毎リクエスト signature を inspect (優先度: 中)

[src/fast_domain/auth/backend.py:41-55](../../../src/fast_domain/auth/backend.py#L41-L55):

```python
async def _call_dependency(dependency, *args, **kwargs):
    ...
    signature = inspect.signature(dependency)
    accepted_kwargs = {
        name: value for name, value in kwargs.items()
        if name in signature.parameters
    }
    ...
```

- `current_user` / `current_active_user` / `current_user_optional` が
  Depends 解決のたびにこのコードを通る
- `inspect.signature()` は内部で stale cache を抱えていない（Python 標準では Signature
  object を新たに構築）
- `configure_auth()` は dependency を再構築するが、その後 dependency が変わるのは
  config 差し替え時のみ → signature は dependency に対して安定

推奨:
- `_sync_dependency_signature()` 時に `(dependency, frozenset(parameters))` を
  module-level cache し、`_call_dependency()` ではそれを参照
- または `_current_*_dependency_params: frozenset[str]` を `configure_auth()` で
  事前計算し、`_call_dependency` から signature inspect を除去

#### 2.4 `backend.py` の import 時 `configure_auth()` 実行 (優先度: 中)

[src/fast_domain/auth/backend.py:266](../../../src/fast_domain/auth/backend.py#L266) は
モジュール import 時に `configure_auth()` を実行する。

- `create_auth_router()`（`api/routes/__init__.py:20`）と
  `create_auth_test_client()`（`testing.py:274`）でも明示的に `configure_auth()` を呼ぶ
- backend.py 単体 import 時に `load_auth_config_or_default()` の fallback が走り、
  `_fastapi_users` が build される。後続の `create_auth_router()` で再構築されるが、
  最初の build は捨てられる
- production の起動時には `auth.api` の router 解決経由で `configure_auth()` が
  呼ばれるため、import 時 build は冗長

推奨:
- backend.py の module-level `configure_auth()` 行を削除
- `get_*_dependency()` の lazy フォールバック（`or configure_auth().current_user(...)`）が
  すでに存在するため、削除しても import-時 dependency 取得には影響しない
- どうしても import 時に warm up したいなら、`fast_domain.app.create_app()` 側で
  明示的に呼ぶ方針に統一

#### 2.5 `get_token_expiration_metadata` が JWT を再 decode (優先度: 低)

[src/fast_domain/auth/jwt.py:46-65](../../../src/fast_domain/auth/jwt.py#L46-L65) は
発行直後の token を `jwt.decode(verify_signature=False)` で読んで `exp` を抽出する。

- `FastDomainJWTStrategy.write_token()` 自体が `now + lifetime_seconds` を計算済み
- 不要な base64 decode と JSON parse が `/auth/login` のホットパスに乗っている
- ライブラリ的には軽量だが、書く側で `exp` を返せば decode 自体不要

推奨:
- `FastDomainJWTStrategy.write_token()` を `(token, exp_epoch)` 等のタプルにするか、
  `_last_issued_exp` を返す helper を追加して、`/auth/login` 側で decode せずに
  metadata を組む
- もしくは public helper `build_token_expiration_metadata(now, lifetime_seconds)`
  を追加し、login 経路は decode 経由を使わない

### 3. セキュリティ / 整合性

#### 3.1 `UserManager.create()` の admin password ガードが `default_admin_role` 一致のみ (優先度: 中)

[src/fast_domain/auth/manager.py:108-117](../../../src/fast_domain/auth/manager.py#L108-L117):

```python
default_admin_role = (
    normalize_role(auth_config.default_admin_role)
    if auth_config.default_admin_role
    else UserRole.ADMIN.value
)
if user_create.role == default_admin_role:
    auth_config.validate_admin_password_for_environment(...)
```

- `default_admin_role` が "superuser" のように custom 設定された環境で、admin endpoint
  経由で `role="admin"` のユーザを作ると default password ガードが発火しない
- 意図は「admin 以上の権限を持つアカウント作成時は default password を許さない」
  はず
- 現状の `User.has_role(UserRole.ADMIN)` セマンティクスとも一致しない

推奨:
- `User(role=...).has_role(UserRole.ADMIN)` 相当の判定で発火させる
- もしくは「admin ロール集合」を `AuthConfig` で定義し、その集合に含まれるロールで
  ガードを発動する
- いずれにせよ、テスト（`tests/unit_tests/test_auth_config.py` か `test_auth_manager.py`）に
  custom admin role 設定 + default password の組み合わせケースを追加する

#### 3.2 `_get_client_ip` の `"unknown"` フォールバックが共有 bucket 化 (優先度: 低)

[src/fast_domain/auth/rate_limit.py:350-361](../../../src/fast_domain/auth/rate_limit.py#L350-L361):

- `request.client is None` または `host` 空のとき、文字列 `"unknown"` を返す
- このフォールバック値は IP hash bucket および email_ip bucket の鍵に混ざる
- 実利用上は `request.client` は常に設定されるが、TestClient 経由 / 異常な ASGI 構成で
  `"unknown"` が共有されるとレート制限がグローバルになる

推奨:
- `client.host` が取れない場合、その request は IP / email_ip カウンタを更新しない
  （email-only バケットだけ使う）よう分岐する
- もしくは `_get_client_ip()` が `None` を返し、bucket 構築側でスキップする

#### 3.3 `tasks/auth.py` `print` の運用情報 (優先度: 低)

[src/fast_domain/auth/scripts/create_admin.py:104-107](../../../src/fast_domain/auth/scripts/create_admin.py#L104-L107) と
[src/fast_domain/auth/tasks/auth.py:131-134](../../../src/fast_domain/auth/tasks/auth.py#L131-L134)
は秘密情報を出さない設計だが、`Email`、`key_id`、`private_key_path` が plain text
で stdout に出る。CI / journal にそのまま流れる構成では PII 観点でレビューが
必要。

推奨:
- 既存設計上は許容と判断されているが、run book / guide に「admin email や生成 key の
  ファイルパスが標準出力に流れる」旨を明示
- masking が必要な環境向けに、`auth.create-admin --quiet` / `auth.generate-rs256-keypair --quiet`
  オプションを検討

### 4. ドキュメント整合性

#### 4.1 `implementation_check.md` の API パス記述が古い (優先度: 低)

[docs/guides/auth/implementation_check.md:13](../../../docs/guides/auth/implementation_check.md#L13)
は `API: src/fast_domain/auth/api/routes.py` と単一ファイルを指しているが、
#120 で `src/fast_domain/auth/api/routes/` パッケージ構成に分割済み（`login.py` /
`register.py` / `admin.py` / `profile.py` / `jwks.py` / `_shared.py`）。

推奨:
- `api/routes/` の現行構成と各ファイルの責務を `implementation_check.md` の
  Current Structure セクションに反映する
- 関連: `Tests That Cover Current Auth Behavior` の項にも `tests/unit_tests/test_auth_normalization.py`
  と `tests/unit_tests/test_auth_backend.py` を追記

## 期待される動作

- 未使用 API (`inject_current_user_dependency` / `LoginRequest` / `RepomBase` fallback) が
  整理され、guide と code が一致する
- `InMemoryLoginRateLimitStore` が長期実行プロセスでメモリ無制限増加しない
- `RedisLoginRateLimitStore.increment` が key TTL を欠落しない（atomic 化）
- `_call_dependency` のリクエストごとの `inspect.signature` 呼び出しが解消される
- backend.py 末尾の import 時 `configure_auth()` が削除され、bootstrap 経路が router
  経由に統一される
- `UserManager.create()` の default-password ガードが custom admin role でも発火する
- guide / implementation_check の `api/routes/` 記述が現行構成と一致する

## 実装計画

各論点を下記 Phase に分けて段階的に対応する想定。

1. **Phase 1 — デッドコード / 整合性整理**（低リスク）
   - `inject_current_user_dependency` 削除（または `__all__` 追加）
   - `LoginRequest` の整理方針を確定し、削除 or `OpenAPI` request schema に組み込み
   - `models.py` の `RepomBase` fallback を撤去
   - `implementation_check.md` の API 構成記述を `api/routes/` に合わせる

2. **Phase 2 — Login rate limit の正確性**（中リスク）
   - `InMemoryLoginRateLimitStore` の sweep / 上限導入
   - `RedisLoginRateLimitStore.increment` の atomic 化
   - production で `store="memory"` を使った場合の startup warning
   - `_get_client_ip` の `"unknown"` バケット共有問題の解消
   - 新挙動を `tests/unit_tests/test_auth_rate_limit.py` に追加

3. **Phase 3 — backend / dependency パフォーマンス**（中リスク）
   - `_call_dependency` の signature inspect cache
   - backend.py の module-level `configure_auth()` を削除
   - `get_token_expiration_metadata` の decode 撤去 or `write_token` 戻り値に exp を含める

4. **Phase 4 — admin password / セキュリティ整合**（低リスク）
   - `UserManager.create()` の default password ガードを admin ロール集合ベースに変更
   - `validate_admin_password_for_environment` の対象を guide で明文化
   - 関連 unit test 追加

各 Phase は独立してマージ可能とし、`poetry run pytest tests/unit_tests`、
`tests/integration_tests/test_auth_integration.py`、`tests/integration_tests/test_optional_auth.py`、
`tests/integration_tests/test_cookie_auth.py`、`tests/integration_tests/test_create_admin_command.py`
を都度確認する。

## 完了基準

- 上記 Phase 1〜4 の論点が（実施 or 見送り判断 + 理由記録）で結着している
- `docs/guides/auth/README.md` と `docs/guides/auth/implementation_check.md` が
  現行コードと一致する
- 既存の auth 関連 unit / integration test が green
- 新規追加した rate limit 関連の test（memory sweep / Redis atomic / unknown bucket）が
  green
- `poetry run invoke auth.status` / `auth.doctor` が引き続き動作する

## 関連ドキュメント

- [docs/guides/auth/README.md](../../guides/auth/README.md)
- [docs/guides/auth/implementation_check.md](../../guides/auth/implementation_check.md)
- [#069 auth refactoring (first round)](../completed/069_auth_refactoring_backward_compat_duplicate_performance.md)
- [#118 auth refactoring (JWT ops follow-up)](../completed/118_auth_refactoring_jwt_ops_followup.md)
- [#120 auth API routes endpoint split](../completed/120_auth_api_routes_endpoint_split.md)
- [#121 auth DynamicDependency removal](../completed/121_auth_dynamic_dependency_removal.md)
- [#125 auth login rate limit contract](../completed/125_auth_login_rate_limit_contract.md)
