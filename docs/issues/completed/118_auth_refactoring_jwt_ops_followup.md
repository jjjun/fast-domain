# Issue: auth リファクタリング — JWT 運用機能追加後の重複・デッドコード・構造論点

## ステータス
- **作成日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 中

## 背景

`docs/issues/completed/069_auth_refactoring_backward_compat_duplicate_performance.md` で
auth リファクタリング第一弾を実施済み。その後に追加された機能:

- #057 admin ユーザ管理 + role ベース認可
- #094 bio フィールド
- #097 optional dependency / schema 整理
- #116 JWT 検証契約 + JWKS endpoint
- #117 JWT 運用タスク (`auth.status` / `auth.doctor` / `auth.generate-rs256-keypair`)

これらの追加で `src/fast_domain/auth/` 配下が再び肥大化し、新たな重複・デッドコード・構造的負債が観測された。
本 issue は #069 の follow-up として、現行コードの棚卸しと整理範囲を確定する。

## 問題説明

### 1. デッドコード / 未使用機能

#### 1.1 `decorators.py:88-97` `require_auth()` が未使用 (優先度: 高)

`tests/unit_tests/test_auth_decorators.py` でのみ参照されており、本体 (`api/routes.py`、`dependencies.py`、guides) では使用されていない。
guide には `require_admin()` / `get_current_user_with_role(...)` を使うと明記されており、`require_auth()` は API 設計外。

- 推奨: 関数本体を削除 → テスト側も削除
- `__init__.py:18` の docstring から `require_auth` の言及を削除する

#### 1.2 `dependencies.py:24` `get_current_verified_user` が未使用 (優先度: 高)

`backend.py:219-220` (`get_current_verified_user_dependency`) と
`backend.py:229` (`current_verified_user` DynamicDependency) を経由して `dependencies.py:24` で再エクスポートしているが、
本体コード・テスト共に呼び出し元なし。`docs/guides/auth/README.md:360` は
「現在メール検証機能は実装されていないため、本番コードで使用してはならない」と明記。

- 推奨: dependency 本体・DynamicDependency・getter を一括削除し、メール検証機能を実装する際に再導入する
- 残置するなら、現状の guide コメントだけでなく `dependencies.py` 側にも警告コメントを足す

#### 1.3 `models.py:25` `UserRole.GUEST` の運用不明 (優先度: 低)

- ロール代入箇所は皆無 (`config.auth.default_user_role="user"`、`default_admin_role="admin"`)
- `models.py:60` の `has_role` 階層で参照されているのみ
- 公開可視化 / 認可セマンティクスとの関係が docs に記載されていない

削除可: 階層からも GUEST を外し、必要なら future ticket で復活。

#### 1.4 `api/routes.py:42` `router = APIRouter()` が即座に上書きされる (優先度: 低)

```python
router = APIRouter()                # line 42 — 未使用、すぐに失われる
...
router = create_auth_router()       # line 393
```

- 推奨: `line 42` の `router = APIRouter()` 行を削除

#### 1.5 `api/routes.py:43` `logger = get_logger(__name__)` が未使用 (優先度: 低)

ファイル内で `logger.*` 呼び出しは無い。`from repom.logging import get_logger` も同時に削除可能。

### 2. 重複した記述

#### 2.1 `from fast_domain.config import config` の try/except 反復 (優先度: 中)

同じ defensive import パターンが以下の場所で繰り返されている:

- `backend.py:56-83` (get_jwt_strategy) / `:104-109` (bearer transport) / `:116-134` (cookie transport) / `:141-149` (auth backends)
- `api/routes.py:50-69` / `:94-107` / `:119-130`
- `manager.py:64-69` / `:111-117` / `:137-142`
- `scripts/create_admin.py:31-38`

問題:
- 各箇所の fallback 値が散らばっており、`backend.py:78` (`["fastapi-users:auth"]`) と `routes.py:62` (`/auth`) のように現行 default と将来的にずれる温床
- 本番では `fast_domain.config` は必ず存在するため、`ImportError` 想定は実質テスト用 fallback
- routes 関数内の毎回 import + try/except によりコードノイズが大きい

推奨:
- `auth/_config.py` などに `load_auth_config_or_default()` を集約
- backend 系は import 時に config snapshot を取得する `_AuthRuntime` データクラスを構築
- ImportError fallback は専用のテスト fixture に寄せ、本体ロジックから try/except を除去する

#### 2.2 cookie 設定の取得・引き渡しの重複 (優先度: 中)

`api/routes.py:94-105` (login) と `:119-128` (logout) で同じ 4 つの cookie kwargs を読み出している。

- 推奨: `backend.py` に `apply_login_cookie(response, token)` / `clear_auth_cookie(response)` を追加し、routes からは関数呼び出しのみに

#### 2.3 `normalize_*` 関数の責務分散 (優先度: 中)

`manager.py:23-52` で `normalize_display_name` / `normalize_avatar_url` / `normalize_bio` / `normalize_role` を定義し、
`api/routes.py:19-23` と `scripts/create_admin.py:82` から個別に import。
`scripts/create_admin.py:10-19` には独自の `_derive_display_name` も存在し、normalize 系と意図が重複。

- 推奨: `auth/normalization.py` (または `models.py` 内のクラスメソッド) に集約
- `scripts/create_admin.py` は `_derive_display_name` を normalize 系に統合
- 現状 bio が `create_admin` 経由では normalize 適用されないため、統一すれば見落としも解消

#### 2.4 `is_superuser=False` 上書きの重複 (優先度: 低)

`api/routes.py:212` (admin_create_user)、`:282` (admin_update_user)、`scripts/create_admin.py:98`
の 3 箇所で「fastapi-users 互換のため `is_superuser=False`」を毎回明示。

- 推奨: `User.__init__` で常に `False` 固定 (`Mapped` の default を `False` のまま、書き戻しはやめる)
- もしくは `is_superuser` カラム自体の段階的削除を別 issue で計画 (#057 の延長線)

### 3. 構造的な問題

#### 3.1 `api/routes.py` の責務集中 (393 行) (優先度: 中)

login / logout / register / admin CRUD / profile / JWKS が同一ファイル + 同一クロージャ。
`create_auth_router()` 関数が 300 行を超え、ローカル関数 (`_to_managed_user_read`、`_raise_invalid_password`) も内包。

推奨分割:

- `api/routes/login.py` (login / logout)
- `api/routes/register.py` (public register)
- `api/routes/admin.py` (admin CRUD)
- `api/routes/profile.py` (me / profile)
- `api/routes/jwks.py`

`create_auth_router()` 内では include_router でまとめる。

#### 3.2 `routes.py:393` で import 時に `create_auth_router()` 実行 (優先度: 中)

```python
router = create_auth_router()   # line 393, モジュール import 時に実行
```

問題:
- import 時の `config` snapshot で JWKS endpoint の有効/無効が固定される
- `config_hook` でこのモジュールより後に RS256 鍵を読み込むケースで JWKS 公開漏れの可能性
- `configure_auth()` の二重呼び出し (line 48 ＋ 後段の router 自動登録)

推奨: router 自動登録 (`#037A`) のフックから `create_auth_router()` を遅延呼び出しする形に統一する。

#### 3.3 `backend.py` の `DynamicDependency` 機構 (優先度: 中)

`DynamicDependency` (line 32-51) + 4 つのモジュール global と `configure_auth()` の組み合わせで、
FastAPI dependency を動的差し替えするための独自機構を維持している。

- グローバル状態に強く依存し、テストの並列化や config の差し替えで状態漏れリスク
- `__signature__` の動的差し替えが必要なのは FastAPI Users の `current_user(...)` を遅延構築するため

推奨:
- `configure_auth()` を `app.lifespan` または router 構築フックの一回呼び出しに限定
- 各 endpoint からは `Depends(get_fastapi_users().current_user(...))` を直接書く方が読みやすい
- または DI コンテナ (`app.dependency_overrides`) を活用して書き換える

最低限の改善: `DynamicDependency.__call__` で毎回 `inspect.isawaitable` 判定をやめ、
`configure_auth()` 時に `is_coroutine` を 1 度判定してフラグキャッシュする。

#### 3.4 `__init__.py:14-19` の docstring が現行 API と不一致 (優先度: 低)

```python
# スキーマ
from fast_domain.auth.schemas import UserCreate, UserRead, UserUpdate

# デコレータ
from fast_domain.auth.decorators import require_role, require_auth
```

- guide では `ManagedUserRead` / `PublicUserCreate` / `AdminUserCreate` / `AdminUserUpdate` / `ProfileUpdateRequest` が主流
- `require_auth` は本 issue で削除候補

推奨: `__init__.py` の Usage docstring を guide と一致させる。

### 4. パフォーマンス

#### 4.1 `get_jwt_strategy()` が毎回 RS256 鍵を再構築 (優先度: 中)

`backend.py:54-99` は

- 毎回 `config.auth` 全項目を読み出し
- `validate_production_safety()` を再実行 (asymmetric path)
- `FastDomainJWTStrategy` を都度 new

`AuthenticationBackend(get_strategy=get_jwt_strategy)` のため、トークン検証/発行のたびに呼ばれる可能性。
`JWTStrategy.__init__` 内部で encode/decode key の prepare がかかる (`PyJWKey` の prepare)。
HS256 では低コストだが RS256 では PEM パース → RSA 鍵オブジェクト構築が起動コスト。

推奨:
- `_jwt_strategy_cache` を `(secret, public_key, algorithm, key_id, issuer, audience, lifetime)` キーで保持
- もしくは `configure_auth()` で 1 度作って `_current_strategy` を保持し、`get_jwt_strategy()` はそれを返すだけ
- config の差し替えは `configure_auth()` を再実行することで cache を捨てる

#### 4.2 admin_create_user の二重 commit (優先度: 低)

`api/routes.py:185-215`:

1. `user_manager.create()` 内で 1 回 commit (FastAPI Users)
2. `user.is_active = payload.is_active`、`user.role = normalize_role(...)`、`user.is_superuser = False` を上書き
3. 再度 `session.add(user) + commit()`

問題:
- `manager.create()` 後の `payload.role` 上書きは `manager.py:111-117` のロジックと重複 (manager 側で normalize 済み)
- `is_active` も DB default True、`payload.is_active` default True なので毎回同じ値で update
- 二重 commit は admin 操作頻度では問題ないが、設計の重複として整理対象

推奨: `manager.create()` に `is_active` を渡せるようにし、route 側の二段階更新は不要にする。
もしくは `admin_create_user` は manager を使わず、直接 ORM で完結させる。

#### 4.3 `scripts/create_admin.py:46` で `CryptContext` を都度生成 (優先度: 低)

`manager.py:55-71` で `lru_cache` 済みの helper があるのに、`create_admin` だけ独自に `CryptContext` を作っている。

推奨: `get_password_helper()` を経由して `password_helper.hash(password)` を使う。

### 5. セキュリティ

#### 5.1 `cookie_samesite="none"` + `cookie_secure=False` の検証漏れ (優先度: 中)

`config.py:112-142` の `validate_production_safety` は

- `cookie_secure=False` → fail
- `samesite="none"` → 検証なし

modern ブラウザは `SameSite=None` を `Secure=True` 必須とするが、
production の `cookie_secure=True` enforcement と組み合わせれば実害は薄い。
ただし非 production の dev 環境で `samesite="none"` にしている場合、ブラウザに弾かれて気付きにくい。

推奨: `samesite=="none"` のときは production 関係なく `cookie_secure=True` を要求し、
config 構築時の早期エラーで通知する。

#### 5.2 `manager.py:104-125` `UserManager.create()` が `default_admin_password` を許容 (優先度: 低)

`scripts/create_admin.py:41-44` は `validate_admin_password_for_environment` を呼ぶが、
admin API (`admin_create_user`) → `user_manager.create()` 経由では同チェックが走らない。

- 「admin API からは admin only」「default password は config に設定された場合のみ」なので影響範囲は限定
- それでも guard を統一すべき

推奨: `UserManager.create()` 冒頭で `config.auth.validate_admin_password_for_environment(...)` を呼ぶ
(role が admin かつ password が default のときのみ fail)。

#### 5.3 `access_token_include_role=True` の役割が docs/コードで明確化されていない (優先度: 低)

- README には「UI 分岐や早期 render hint 用」と明記されている
- ただし `jwt.py:82-85` で role claim は token に書き込まれるが、`read_token` は role claim を一切検証/読み出ししない (これは正しい)
- 一方 `models.User.role` が更新されたとき token は古い role を持ち続ける
- 「role claim はソースオブトゥルースではない」ということを `jwt.py` のコメント / 型シグネチャでも明示するとセキュアコーディング上の誤読を避けられる

推奨: `FastDomainJWTStrategy.__init__` 周辺に「role claim は表示用、認可は DB role を使うこと」とコメント追記。

## 期待される動作

- 未使用関数 (`require_auth`、`get_current_verified_user`) と未使用変数 (`router = APIRouter()`、`logger`) が消える
- `from fast_domain.config import config` の try/except が 1 箇所に集約される
- `normalize_*` 系が単一モジュールに集約され、`scripts/create_admin.py` も同経路を使う
- `api/routes.py` がエンドポイント単位で分割される
- `get_jwt_strategy()` が config 不変なら同一インスタンスを返す (lru_cache 相当)
- `cookie_samesite="none"` + `cookie_secure=False` を起動時に拒否する
- `UserManager.create()` が `default_admin_password` を本番でブロックする

## 実装計画

このまま全部一括ではなく、以下の段階で PR を分けるのが望ましい:

1. **Phase 1 — デッドコード除去** (低リスク)
   - `decorators.require_auth` 削除 + テスト調整
   - `dependencies.get_current_verified_user` / `backend.current_verified_user` 削除
   - `routes.py:42` の dummy `router`、`routes.py:43` の未使用 logger 削除
   - `__init__.py` の Usage docstring 更新

2. **Phase 2 — 重複統合**
   - `auth/_config_loader.py` (仮) で config snapshot を集約
   - `normalize_*` の集約と `create_admin` 連携
   - `is_superuser=False` の重複箇所を 1 箇所に集約

3. **Phase 3 — 構造整理**
   - `api/routes.py` を `api/routes/` パッケージに分割
   - `routes.py:393` の即時 `create_auth_router()` を delayed registration に変更
   - `DynamicDependency` の単純化検討 (互換性のため別 PR)

4. **Phase 4 — パフォーマンス / セキュリティ**
   - `get_jwt_strategy` キャッシュ
   - admin_create_user 二重 commit の解消
   - `samesite="none"` 検証 / `validate_admin_password` 統一

各 phase は独立して mergeable にし、テストの green を確認してから次に進む。

## 完了基準

- 上記 Phase 1〜4 の論点で対応可否が決定し、対応する PR が main にマージされている、または見送り判断 (理由付き) がこの issue にメモされている
- `docs/guides/auth/README.md` と新コードの記述に齟齬がない
- `tests/unit_tests/test_auth_decorators.py` と `tests/integration_tests/test_auth_decorator_crud_integration.py` を含む既存テストが green
- `poetry run invoke auth.status` / `auth.doctor` が引き続き動作

## 対応メモ: 2026-05-06

今回対応済み:

- Phase 1:
  - `decorators.require_auth` を削除し、該当 unit / integration test を `require_role("user")` ベースへ更新。
  - `dependencies.get_current_verified_user` / `backend.current_verified_user` / verified dependency getter を削除。
  - `api/routes.py` の import 時 dummy `router = APIRouter()` と未使用 `logger` を削除。
  - `UserRole.GUEST` と role 階層から guest を削除。
  - `auth/__init__.py` の Usage docstring と `docs/guides/auth/README.md` を現行 API に合わせて更新。

- Phase 2:
  - `auth/_config.py` に `load_auth_config_or_default()` を追加し、`backend.py` / `api/routes.py` / `manager.py` / `scripts/create_admin.py` の defensive config import を集約。
  - `auth/normalization.py` に profile / role normalization と display name derivation を集約。
  - `scripts/create_admin.py` を `get_password_helper()` と normalization 経由に変更。
  - login/logout cookie 操作を `backend.apply_login_cookie()` / `backend.clear_auth_cookie()` に集約。

- Phase 3:
  - router discovery が `ROUTERS = (create_router_factory,)` を受け取れるようにし、`fast_domain.auth.api` は import 時に `create_auth_router()` を実行しない形へ変更。

- Phase 4:
  - `get_jwt_strategy()` を config key ベースでキャッシュし、同一設定では同一 strategy instance を返すように変更。
  - `admin_create_user` の二重 commit を解消し、`UserCreate` に `is_active` / compatibility flags を渡して作成時に完結。
  - `cookie_samesite="none"` + `cookie_secure=False` を環境に関係なく拒否。
  - `UserManager.create()` でも production の default admin password を拒否。
  - `jwt.py` に role claim は表示 hint であり、認可は DB role を使う旨をコメント追記。

検証:

- `poetry run pytest tests/unit_tests/test_auth_decorators.py tests/unit_tests/test_auth_models.py tests/unit_tests/test_auth_config.py tests/unit_tests/test_auth_backend.py tests/unit_tests/test_auth_normalization.py tests/unit_tests/test_routes.py tests/integration_tests/test_auth_decorator_crud_integration.py tests/integration_tests/test_auth_integration.py tests/integration_tests/test_create_admin_command.py -q` → 88 passed
- `poetry run pytest tests/unit_tests -q` → 689 passed, 6 skipped
- `poetry run invoke auth.status` → pass
- `poetry run invoke auth.doctor` → pass

未対応として分離:

- `api/routes.py` の endpoint 単位ファイル分割は、差分が大きく review 単位を分けるべきため [#120](./120_auth_api_routes_endpoint_split.md) で扱う。
- `DynamicDependency` の全面置換は FastAPI Users dependency signature と既存 test fixture への影響が大きいため [#121](./121_auth_dynamic_dependency_removal.md) で扱う。

## 関連ドキュメント

- [docs/guides/auth/README.md](../../guides/auth/README.md)
- [#069 auth refactoring (first round)](../completed/069_auth_refactoring_backward_compat_duplicate_performance.md)
- [#057 auth admin user management](../completed/057_auth_admin_user_management.md)
- [#087 production auth safety defaults](../completed/087_production_auth_safety_defaults.md)
- [#097 auth optional dependency と schema/docs 整理](../completed/097_auth_optional_dependency_and_schema_docs_refactor.md)
- [#116 auth JWT 検証契約と JWKS](../completed/116_auth_jwt_verification_contract_and_jwks.md)
- [#117 auth JWT 運用タスク](../completed/117_auth_jwt_ops_tasks.md)
