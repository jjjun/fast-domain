# fast-domain Config Hook Guide

## Current Basis

fast-domain の config hook 基盤は `basekit.config_hook` を直接利用します。
`FastDomainConfig` は `basekit.config_hook.Config` を継承し、`CONFIG_HOOK` 適用後に `config.init()` を実行します。
そのため、`config.py` の生値だけでは最終的な runtime 設定を判断できません。

`submod/repom/repom/config.py` は repom 固有設定の補助資料です。fast-domain の config hook 判断では、fast-domain guide と basekit 実装を基準にします。

## 概要

`fast_domain.config` は `FastDomainConfig` を組み立てた後に `CONFIG_HOOK` を適用し、
その後に `config.init()` を実行します。

つまり、`config.py` の生値だけでは最終的な runtime 設定は判断できません。

関連ファイル:

- `src/fast_domain/config.py`
- `src/fast_domain/config_hook.py`
- `basekit.config_hook`

## 関連ガイド

- [Feature Declaration Guide](./feature/feature_declaration_guide.md)

router / task / model の最終解決は feature declaration によるため、
config hook を読むときも declaration ベースの挙動を前提にしてください。

## files 設定の扱い

file 関連設定は `config.files` に集約されています。

主な項目:

- `config.files.upload_path`
- `config.files.upload_file_path`
- `config.files.upload_asset_path`
- `config.files.default_group`
- `config.files.max_file_size`
- `config.files.max_request_body_bytes`
- `config.files.max_json_body_bytes`
- `config.files.max_urlencoded_body_bytes`
- `config.files.allowed_extensions`
- `config.files.allowed_mime_types`

`max_*_body_bytes` は request body のサイズ上限です。既定値、content type の判定、
route ごとの上限との関係は [Files Guide](./files/README.md#size-limits) を参照してください。

実際の path 解決は `data_path` を踏まえて helper で行います。

例:

- `config.files.resolve_upload_path(config.data_path)`
- `config.files.resolve_upload_kind_path(config.data_path, "file")`
- `config.files.resolve_upload_kind_path(config.data_path, "asset")`

## 現在の upload layout

upload root 配下は用途別に分かれます。

```text
uploads/
  files/
    <group>/
  assets/
    <group>/
```

意味:

- 通常 file upload: `uploads/files/<group>/...`
- file-backed asset: `uploads/assets/<group>/...`

override がなければ default は次です。

- file root: `<data_path>/uploads/files`
- asset root: `<data_path>/uploads/assets`
- file default path: `<data_path>/uploads/files/general`

## hook で override できるもの

hook では shared root と split root のどちらも構成できます。

よく調整する項目:

- `config.data_path`
- `config.files.upload_path`
- `config.files.upload_file_path`
- `config.files.upload_asset_path`
- `config.files.default_group`

`config.init()` は hook 適用後の値を使って directory を解決します。

## feature 解決の考え方

`FastDomainConfig` では router / task / model の解決が複数ソースから行われます。

- 明示設定を先に読む
- feature による自動追加を後で適用する
- 重複は除去する

確認すべきメソッド:

- `config.get_router_paths()`
- `config.get_task_packages()`
- `config.get_model_locations()`

### router

- 生値: `config.router_paths`
- 自動追加: `feature_registry.py` の `router_path` / `router_path_attr`

### task

- 生値: `config.tasks.task_packages`
- 自動追加: `feature_registry.py` の `task_packages` / `task_packages_attr`

### model

- 生値: `config.model_locations`
- 自動追加: `feature_registry.py` の `model_locations` / `model_locations_attr`

最終的な挙動を確認したい場合は、生値ではなく `get_*` メソッドの結果で判断してください。

### router / task package の許可 prefix

`config.router_paths` / `config.tasks.task_packages` に指定する package は、
`config.allowed_package_prefixes`（既定 `{"fast_domain."}`）のいずれかで始まる必要があります。
範囲外の package を指定するときは、hook で prefix を追加してください。

```python
def hook_config(config):
    config.router_paths = ["myapp.routes"]
    config.allowed_package_prefixes.add("myapp.")
    return config
```

追加を忘れた場合の挙動:

- router: `discover_routers()` は範囲外の package を discovery の失敗として扱い、
  その package は import しません。`discovery_strict` が `True` の場合は、範囲外の package
  名を含む `DiscoveryStrictError` を送出し、`load_routers()` もそのまま再送出するため、
  app の起動が失敗します。`False` の場合は範囲外の package を ERROR ログに出して他の
  package の発見を続け、残りの router だけが登録されます。登録できる router が 1 つも
  なければ `No routers were registered ...` を ERROR ログに出して `load_routers()` は
  `None` を返します。`discovery_strict` が `False` のとき、`load_routers()` がその他の例外を
  受けた場合も ERROR ログに出して `None` を返します（`True` のときは再送出します）。
- task: invoke loader は組み込み prefix（`fast_domain.` / `src.` / `app.` / `myapp.` /
  `tasks` / `tests.`）と `config.allowed_package_prefixes` の和集合で検証します。
  どちらにも合わない package は router と同じく discovery の失敗として扱い、
  `discovery_strict` が `True` なら `DiscoveryStrictError`、`False` なら ERROR ログを出して
  その package の task だけを読み込みません。

## Discovery strictness

`FastDomainConfig.discovery_strict` は router / task package / model discovery の失敗時の
動作を切り替えます。既定値は `False` で、失敗をログに記録して読み込みを続けます。
`True` にすると、失敗した module と例外を含む `DiscoveryStrictError` を送出し、app、
`invoke --list`、worker の起動を失敗させます。`CONFIG_HOOK` で有効化できます。

CI では、壊れた package を見逃さないよう `discovery_strict = True` を推奨します。
`model_import_strict` は fast-domain の設定ではなくなり、`discovery_strict` に統合されました。

fast-domain 自身の `apply_model_settings()`（`config_hooks/model.py`）は
`src.` / `repom.` / `fast_domain.` を追加します。下流 project の hook がこの helper を
呼ばない場合は、自前で prefix を追加してください。

## 中間 service のポリシー

upload 系 service では、`upload_kind` と `group` の意味を service 側で解釈します。
中間設定が保存先を決めるため、service 利用側で `"uploads/..."` を直接組み立てないでください。

## hook module の import 制約

`repom.config` は自身の import 中に `CONFIG_HOOK` の module を読み込みます。
そのため config hook module (`fast_domain.config_hook` など) は、module level で
`repom.config` を import する package (たとえば `repom.alembic`) を import してはいけません。
import すると `import repom` が `ConfigHookLoadError` (循環 import) で失敗し、app、
`invoke`、pytest がすべて起動できなくなります。必要な定数は hook 内に写して持ち、
値の一致は test で固定してください (`tests/unit_tests/test_config_hook_import_cycle.py`)。

## hook 例

```python
def hook_config(config):
    config.router_paths = ["src.routes"]
    config.allowed_package_prefixes.add("src.")  # 許可しないと src.routes の router は登録されない
    config.lifecycle_hooks.append("src.db:database_lifespan")
    config.server_port = 9000
    config.files.upload_path = "/app/shared_uploads"
    config.files.default_group = "anime"
    return config
```

`src.` を許可しなかったときの挙動は、「[router / task package の許可 prefix](#router--task-package-の許可-prefix)」のとおりです。
`discovery_strict` が `False` なら、`src.routes` を ERROR ログに出して読み飛ばし、他の package の router は登録します。
`True` なら、`DiscoveryStrictError` で app の起動が失敗します。

split root の例:

```python
def hook_config(config):
    config.files.upload_path = "/app/shared_uploads"
    config.files.upload_asset_path = "/app/shared_uploads/assets"
    config.files.upload_file_path = "/app/shared_uploads/files"
    return config
```

## 設定値の override 推奨パターン

環境変数・TOML・その他の外部ソースで設定値を上書きする場合は、
**override の適用順を `hook_config()` 内に明示する** ことを推奨します。

```python
from fast_domain.config_hooks.assets import apply_asset_env_overrides
from my_app.config_hooks.assets import apply_asset_toml_overrides

def hook_config(config):
    ...
    apply_asset_env_overrides(config)   # 1. env を適用
    apply_asset_toml_overrides(config)  # 2. TOML を上書き（より優先度が高い）
    return config
```

この書き方により:

- どのソースから設定が読み込まれるかが一目でわかる
- 優先度（後に呼ばれた方が勝つ）がコードで表現される
- 各 override helper を独立して単体テストできる

### 優先度の決め方

| 順序（低 → 高） | 手法 | 向いている用途 |
|---|---|---|
| 1 | ハードコード | 変わらないデフォルト値 |
| 2 | `exec_env` 分岐 | 環境ごとの恒久的な差分 |
| 3 | env 変数 overlay | CI/CD・一時的な差し替え |
| 4 | TOML / ファイル overlay | プロジェクト固有の静的設定 |

**env より TOML を優先したい場合**は env → TOML の順に呼ぶ。
**env で実行時に上書きしたい場合**は TOML → env の順に呼ぶ。
どちらを優先するかを先に決めてから実装する。

### TOML overlay helper の配置

TOML 読み込みを伴う helper は `config_hooks/` の別ファイルに切り出し、
`config_hooks/assets.py`（env のみ）と依存を分離することを推奨します。

```text
config_hooks/
├── assets.py        # apply_asset_env_overrides（os のみ依存）
└── assets_toml.py   # apply_asset_toml_overrides（TOML ライブラリに依存）
```

- `config.py` の default だけで runtime を判断しない
- `config.files.*` は helper 経由で読む
- `config.get_router_paths()` / `config.get_task_packages()` / `config.get_model_locations()` を使って最終解決結果を確認する
- raw path 文字列だけでなく `resolve_*` helper も確認する

## 環境変数例

```env
CONFIG_HOOK=myproject.config_hook:hook_config
```

## Application Exposure Settings

The application factory reads docs/OpenAPI and CORS settings from
`FastDomainConfig` when explicit arguments are not passed to `create_app()`.
Production projects should set these values in `CONFIG_HOOK` instead of
depending on development defaults.

```python
def hook_config(config):
    config.exec_env = "prod"
    config.docs_url = None
    config.redoc_url = None
    config.openapi_url = None
    config.cors_allow_origins = ["https://app.example.com"]
    return config
```

basekit normalizes `exec_env` before choosing the default log level, mapping
`"production"` to `"prod"`. `Config.log_level` returns `INFO` when the normalized
value is `"prod"` and `DEBUG` otherwise. Set the `LOG_LEVEL` environment variable
to override the level explicitly.

Relevant settings:

- `config.docs_url`
- `config.redoc_url`
- `config.openapi_url`
- `config.cors_allow_origins`
- `config.cors_allow_credentials`
- `config.cors_allow_methods`
- `config.cors_allow_headers`
- `config.cors_expose_headers`

See [Production Guide](./production.md) for the recommended production baseline.

## fast-domain Runtime Environment Overrides

`fast_domain.config_hook:hook_config` reads runtime environment variables during startup and applies them to fast-domain and repom config values. The intended order is:

```text
project defaults -> env override helpers -> config.init()
```

Use these overrides when a local run, CI job, or deployment needs different ports, DB connection settings, Docker-facing values, or runtime flags without changing code.

fast-domain runtime env overrides:

| Environment variable | Applied config value | Main use |
|---|---|---|
| `FAST_DOMAIN_SERVER_PORT` | `config.server_port` | Avoid port conflicts or point runtime E2E scripts at a different server port |
| `FAST_DOMAIN_UVICORN_TIMEOUT_KEEP_ALIVE` | `config.uvicorn_timeout_keep_alive` | Reduce idle HTTP keep-alive socket retention under high client churn |
| `FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY` | `config.uvicorn_limit_concurrency` | Bound concurrent accepted connections/tasks before fd pressure wedges the worker. When unset, `apply_server_env_overrides()` derives `floor(RLIMIT_NOFILE soft limit * 0.5)`, clamped to `[128, 8192]`, on platforms that expose `RLIMIT_NOFILE` |
| `FAST_DOMAIN_UVICORN_BACKLOG` | `config.uvicorn_backlog` | Tune the socket listen backlog for the deployment's traffic and kernel limits |
| `FAST_DOMAIN_YOUTUBE_API_KEY` | `config.assets.youtube_api_key` | Inject a YouTube API key from CI/CD or deployment secrets |
| `FAST_DOMAIN_AUTH_SECRET_KEY` | `config.auth.secret_key` | Inject the secret used to sign CSRF tokens and required by the FastAPI Users manager base class. HS* JWTs also use it for signing; RS* JWTs use the configured key files. Applied only when `config.package_name == "fast_domain"`; an empty value is ignored |
| `FAST_DOMAIN_INITIAL_ADMIN_PASSWORD` | `config.auth.default_admin_password` | Seed the initial admin for `create-admin` and the runtime E2E harness. Defaults to `None`, and the literal `admin123` is rejected. Same `package_name` scope and empty-value rule as `FAST_DOMAIN_AUTH_SECRET_KEY` |
| `FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_ENABLED` | `config.assets.youtube_download_po_token_provider_enabled` | Enable the optional bgutil HTTP PO Token provider. Accepts `1`/`true`/`yes`/`on` and `0`/`false`/`no`/`off`; any other value raises `ValueError` |
| `FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_BASE_URL` | `config.assets.youtube_download_po_token_provider_base_url` | Set the provider's local HTTP base URL |
| `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS` | `config.assets.purge_retention_days` | Shorten purge retention in disposable verification environments. `0` is intended for throwaway environments |
| `FAST_DOMAIN_EXTERNAL_FETCH_PROXY_REQUIRED` | `config.assets.external_fetch_proxy_required` | Fail closed when no proxy is configured. Truthy values are `1`, `true`, `yes`, `on`; falsy values are `0`, `false`, `no`, `off`; any other value raises `ValueError`. Unset or empty leaves the hook-set value alone |
| `FAST_DOMAIN_EGRESS_ASSETS_PROXY_URL` | `config.egress.profiles["assets"].proxy_url` | Configure the assets egress profile without ambient proxy variables |
| `FAST_DOMAIN_EGRESS_ASSETS_PROXY_REQUIRED` | `config.egress.profiles["assets"].proxy_required` | Require the configured assets proxy |
| `FAST_DOMAIN_EGRESS_AUTH_PROXY_URL` | `config.egress.profiles["auth"].proxy_url` | Configure the auth egress profile explicitly |
| `FAST_DOMAIN_EGRESS_AUTH_PROXY_REQUIRED` | `config.egress.profiles["auth"].proxy_required` | Require the configured auth proxy |
| `FAST_DOMAIN_ARQ_WORKER_MODULE` | `config.arq.worker_module` | Switch the worker module used by invoke tasks |
| `FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START` | `config.db.postgres_docker_auto_start` | Explicitly enable or disable PostgreSQL Docker bootstrap |
| `FAST_DOMAIN_POSTGRES_DOCKER_START_TIMEOUT` | `config.db.postgres_docker_start_timeout` | Set the PostgreSQL Docker readiness timeout in seconds |
| `FAST_DOMAIN_REDIS_DOCKER_AUTO_START` | `config.arq.redis_docker_auto_start` | Explicitly enable or disable Redis Docker bootstrap |
| `FAST_DOMAIN_REDIS_DOCKER_START_TIMEOUT` | `config.arq.redis_docker_start_timeout` | Set the Redis Docker readiness timeout in seconds |
| `FAST_DOMAIN_AI_ENABLED` | `config.ai.enable` | Enable the HTTP MCP mount without a code edit. Accepts `1`/`true`/`yes`/`on` and `0`/`false`/`no`/`off`; any other value raises `ValueError` |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_ISSUER` | `config.ai.external_auth.issuer` | Used verbatim. One of the four required variables: setting any of ISSUER, JWKS_URL, RESOURCE or ALLOWED_SUBJECTS starts a bundle when `external_auth` is `None`; the optional variables alone never do |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_JWKS_URL` | `config.ai.external_auth.jwks_url` | Used verbatim. Required variable |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_RESOURCE` | `config.ai.external_auth.resource` | Used verbatim. Required variable |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_ALLOWED_SUBJECTS` | `config.ai.external_auth.allowed_subjects` | Comma-separated; entries are stripped and empty entries dropped. Required variable |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_REQUIRED_SCOPES` | `config.ai.external_auth.required_scopes` | Whitespace-separated (a scope token may contain a comma) |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_SCOPES_SUPPORTED` | `config.ai.external_auth.scopes_supported` | Whitespace-separated |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_ALGORITHMS` | `config.ai.external_auth.algorithms` | Comma-separated; entries are stripped and empty entries dropped |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_JWKS_CACHE_SECONDS` | `config.ai.external_auth.jwks_cache_seconds` | Integer; an invalid value raises `ValueError` naming the variable |
| `FAST_DOMAIN_AI_MOUNT_<TOKEN>_EXTERNAL_AUTH_<FIELD>` | `config.ai.mounts[...].external_auth.<field>` | Per-mount copy of the eight `FAST_DOMAIN_AI_EXTERNAL_AUTH_*` variables above, same formats. `<TOKEN>` is the mount name in upper case with every character outside `A-Z`, `0-9` replaced by `_`. Read only by `apply_ai_mount_env_overrides()`, which a hook that declares `config.ai.mounts` calls itself; `hook_config` never reads them |

The `FAST_DOMAIN_AI_*` variables are applied by `apply_ai_env_overrides()` only when `config.package_name == "fast_domain"`, and `hook_config_runtime_check` inherits them. Unset and empty values mean "not set", so with none of them set the dev hook leaves `config.ai.enable` `False` and `external_auth` `None`. Each variable replaces one field of a new bundle copy; the hook's own object is never mutated. Nothing is validated in the helper: a partial set fails startup through `validate_external_auth`, listing every problem. `config.ai.allow_in_production` has no variable on purpose. See [AI (MCP) Guide](./ai/README.md#environment-variables).

The `FAST_DOMAIN_AI_MOUNT_*` variables are different: neither `apply_ai_env_overrides()` nor `hook_config` reads them. A downstream hook that declares `config.ai.mounts` calls `apply_ai_mount_env_overrides(config)` itself, after it has set the list (the same hook calls `apply_ai_external_auth_env_overrides(config)` for the default mount). A deployment whose hook does not call it ignores the variables silently. The helper raises `ValueError` when two mounts map to the same token, when a name maps to an empty token, or when a variable matches no declared mount and field; it checks this only when at least one non-blank `FAST_DOMAIN_AI_MOUNT_` variable is set. The environment never declares a mount. See [Environment variables for mounts](./ai/README.md#environment-variables-for-mounts).

### Auth rate limits

Configure one shared rate-limit store for login, registration, and named
limiters. `rate_limit_store` accepts `"memory"` or `"redis"`; Redis requires
`rate_limit_redis_url`. Login thresholds keep their `login_rate_limit_*` names.
Registration limiting is opt-in through
`registration_rate_limit_enabled`, with defaults of 5 requests per 3600 seconds.

```python
import os


def hook_config(config):
    config.auth.rate_limit_store = "redis"
    config.auth.rate_limit_redis_url = os.environ["AUTH_RATE_LIMIT_REDIS_URL"]
    config.auth.registration_rate_limit_enabled = True
    return config
```

Projects sharing one Redis database should use distinct database indexes.

### Auth tenant mounts

Configure tenant-specific auth settings in `hook_config()` with
`TenantMount`. A mount can also declare its own Google profile; its route
defaults to `{base_path}/google`, and new users use the mount's
`default_user_role` unless the profile sets `signup_role`.

```python
import os

from fast_domain.auth.config import GoogleSignupProfile, TenantMount


def hook_config(config):
    config.auth.enable = True
    config.auth.google_client_id = os.environ["GOOGLE_CLIENT_ID"]
    config.auth.tenant_mounts = [
        TenantMount(
            tenant="tokinuri",
            base_path="/api/tokinuri/auth",
            audience="fast-domain:tokinuri",
            default_user_role="visitor",
            allow_user_registration=True,
            google=GoogleSignupProfile(allow_signup=True),
        ),
    ]
    return config
```

See the [Auth Tenants guide](./auth/tenants.md) for all mount fields,
validation rules, and Google sign-in behavior.

### repom runtime env overrides

For repom config objects, fast-domain sets local defaults first and then calls the runtime env override helpers provided by repom. Explicit env values therefore win over fast-domain local defaults.

Called helper:

- `repom.config_hooks.apply_repom_env_overrides(config)`

| Environment variable | Applied config value | Main use |
|---|---|---|
| `DB_TYPE` | `config.db_type` | Switch between SQLite and PostgreSQL |
| `REPOM_DATABASE_URL` | `config.db_url` | Set the repom DB URL explicitly. Takes precedence over `DATABASE_URL` |
| `DATABASE_URL` | `config.db_url` | Integrate with environments that expose a generic DB URL |
| `SQLALCHEMY_ECHO` | `config.enable_sqlalchemy_echo` | Temporarily enable SQLAlchemy query logging |
| `SQLALCHEMY_ECHO_LEVEL` | `config.sqlalchemy_echo_level` | Switch SQLAlchemy query log detail level |
| `SQLALCHEMY_POOL_SIZE` | `config.db_pool_size` | Set SQLAlchemy QueuePool base connection count |
| `SQLALCHEMY_MAX_OVERFLOW` | `config.db_max_overflow` | Set additional overflow connections above pool size |
| `SQLALCHEMY_POOL_TIMEOUT` | `config.db_pool_timeout` | Set seconds to wait for a pooled connection before timeout |
| `SQLALCHEMY_POOL_RECYCLE` | `config.db_pool_recycle` | Recycle pooled connections after this many seconds. `-1` disables recycle |
| `SQLALCHEMY_POOL_PRE_PING` | `config.db_pool_pre_ping` | Enable or disable connection liveness checks before checkout |
| `SQLALCHEMY_HIDE_PARAMETERS` | `config.sqlalchemy_hide_parameters` | Hide bound parameters in SQLAlchemy logs and error messages (repom default: `true`) |
| `POSTGRES_USER` | `config.postgres.user` | Inject the PostgreSQL user |
| `POSTGRES_PASSWORD` | `config.postgres.password` | Inject the PostgreSQL password from secrets |
| `POSTGRES_HOST` | `config.postgres.host` | Switch to an external PostgreSQL host |
| `REPOM_POSTGRES_DB` | `config.postgres.database` | Switch the PostgreSQL database name |
| `POSTGRES_PORT` | `config.postgres.port` | Override fast-domain PostgreSQL local default (`25434`) |
| `POSTGRES_HOST_PORT` | `config.postgres.container.host_port` | Switch the host port published by the PostgreSQL Docker container |
| `POSTGRES_EXPOSE_TO_LAN` | `config.postgres.container.expose_to_lan` | Expose the PostgreSQL container to the LAN |
| `PGADMIN_DEFAULT_EMAIL` | `config.pgadmin.email` | Inject the pgAdmin login email |
| `PGADMIN_DEFAULT_PASSWORD` | `config.pgadmin.password` | Inject the pgAdmin login password from secrets |
| `PGADMIN_HOST_PORT` | `config.pgadmin.container.host_port` | Switch the host port published by the pgAdmin Docker container |
| `PGADMIN_EXPOSE_TO_LAN` | `config.pgadmin.container.expose_to_lan` | Expose the pgAdmin container to the LAN |
| `REDIS_HOST` | `config.redis.host` | Switch to an external Redis host |
| `REDIS_PORT` | `config.redis.port` | Override fast-domain Redis local default (`26381`) |
| `REDIS_HOST_PORT` | `config.redis.container.host_port` | Switch the host port published by the Redis Docker container |
| `REDIS_EXPOSE_TO_LAN` | `config.redis.container.expose_to_lan` | Expose the Redis container to the LAN |
| `REDIS_PASSWORD` | `config.redis.password` | Inject the Redis password from secrets |
| `REDIS_DB` | `config.redis.database` | Switch the Redis DB index |
| `SQLITE_DB_PATH` | `config.sqlite.db_path` | Switch the SQLite database directory |
| `SQLITE_DB_FILE` | `config.sqlite.db_file` | Switch the SQLite database file name |
| `SQLITE_USE_IN_MEMORY_FOR_TESTS` | `config.sqlite.use_in_memory_for_tests` | Toggle SQLite in-memory mode for test environments |
| `SQLITE_USE_FILE_DB` | `config.sqlite.use_in_memory_for_tests = False` | Compatibility override. Prefer `SQLITE_USE_IN_MEMORY_FOR_TESTS=false` in new code |

### Examples

Inject a port and API key in CI/CD:

```env
FAST_DOMAIN_SERVER_PORT=9000
FAST_DOMAIN_YOUTUBE_API_KEY=<secret>
```

Point an E2E script at a server running on another port:

```bash
FAST_DOMAIN_SERVER_PORT=9000 uv run e2e video --cases all
```

Bound a production API worker's socket pressure:

```env
FAST_DOMAIN_UVICORN_TIMEOUT_KEEP_ALIVE=2
FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY=500
FAST_DOMAIN_UVICORN_BACKLOG=512
```

Override the worker module used by invoke tasks:

```bash
FAST_DOMAIN_ARQ_WORKER_MODULE=myapp.worker uv run invoke tasks.worker-start
```

Disable local Docker bootstrap when using externally managed PostgreSQL / Redis:

```env
FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START=false
FAST_DOMAIN_REDIS_DOCKER_AUTO_START=false
```

Switch repom DB and Redis settings through env:

```env
DB_TYPE=postgres
REPOM_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/fast_domain_dev
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
REDIS_HOST=localhost
REDIS_PORT=6379
```

Tune SQLAlchemy pool behavior for a DB-backed API worker:

```env
SQLALCHEMY_POOL_SIZE=20
SQLALCHEMY_MAX_OVERFLOW=20
SQLALCHEMY_POOL_TIMEOUT=10
SQLALCHEMY_POOL_RECYCLE=1800
SQLALCHEMY_POOL_PRE_PING=true
```

### Notes

- fast-domain-specific env variables are read only by the built-in fast-domain `hook_config()`.
- `FAST_DOMAIN_ARQ_CRON_ENABLED` is a worker launch flag read by the Arq worker
  builder, not a config hook runtime override. Use `tasks.worker-start` or
  `tasks.worker-start-no-cron` for normal operation.
- `FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS` sets the Arq worker's `poll_delay` and is
  also read by the worker builder, not by the config hook.
- `FAST_DOMAIN_DISABLE_RELOAD` is read by `fast_domain.run`, not by the config hook.
  uvicorn auto-reload runs only when `config.exec_env == "dev"`; set
  `FAST_DOMAIN_DISABLE_RELOAD` to `1`/`true`/`yes`/`on` to turn it off there too.
- repom runtime env overrides are applied only when `config.package_name == "repom"`.
- The repom table above lists every variable read by the repom helpers called in
  `repom.config_hooks.apply_repom_env_overrides(config)`.
  Each helper's docstring under `submod/repom/repom/config_hooks/` is the source
  of truth when repom adds more.
- Docker auto-start is not disabled automatically from `DATABASE_URL`, `POSTGRES_HOST`, or `REDIS_HOST`.
  Use the explicit `FAST_DOMAIN_*_DOCKER_AUTO_START` env variables when external infrastructure should be used.
- Downstream projects that need the same repom env behavior should call
  `repom.config_hooks.apply_repom_env_overrides(config)` from their own
  `hook_config()` or `config_hooks/` helpers.

## PostgreSQL / pgAdmin Docker Auto-start

The built-in `fast_domain.config_hook:hook_config` enables PostgreSQL Docker
auto-start for non-test environments:

```python
if config.package_name == "fast_domain":
    config.db.postgres_docker_auto_start = (
        normalize_exec_env(config.exec_env) != "test"
    )
    config.db.postgres_docker_start_timeout = 30
elif config.package_name == "repom":
    config.alembic_script_location = "repom:alembic"
```

When enabled and repom resolves `config.db_type == "postgres"`, the FastAPI app
lifecycle starts PostgreSQL and, when `config.pgadmin.container.enabled=True`,
pgAdmin before DB-backed startup work runs.

repom reuses an existing generated compose file and `.env` when both are
present, and generates files when either is missing. If generation would
replace different secrets in `.env`, it fails closed; use the PostgreSQL or
Redis generate/start task with `--force-regenerate`, or use the corresponding
credential rotation task. When `.env` content changes, repom keeps its previous
content in `.env.bak` with mode `0600` (one prior generation). When auto-start
reuses an existing `.env`, it also refuses to start, and startup fails, if
`POSTGRES_PASSWORD`, `PGADMIN_DEFAULT_PASSWORD` (while pgAdmin is enabled), or
`REDIS_PASSWORD` is set in the process environment to a value other than the
stored one (repom#294). When the variable is unset or equals the stored value,
the stored `.env` stays authoritative. See
[PostgreSQL / pgAdmin Docker](./postgres_docker.md) and
[Redis Docker](./arq/redis_docker.md) for the fixes.

Disable this in production or when using an externally managed PostgreSQL
instance:

```python
def hook_config(config):
    if config.package_name == "fast_domain":
        config.db.postgres_docker_auto_start = False
    return config
```

See [PostgreSQL / pgAdmin Docker](./postgres_docker.md).

## hook_config_runtime_check

`fast_domain.config_hook:hook_config_runtime_check` は、SQLite で standalone 実行する
runtime check 用の hook です。`hook_config()` を呼んだ後で次を上書きします。

- `fast_domain`: `assets.enable = True`、`tasks.enable = False`、`arq.enable = False`、
  PostgreSQL / Redis の Docker auto-start を無効化し、`model_locations` を再解決する
- `repom`: `db_type = "sqlite"`、pgAdmin container を無効化する

通常の `CONFIG_HOOK` の代わりに指定して使います。asset runtime check は、通常の
project hook が有効なときにこの hook を既定にします
（[Assets Testing](./testing/assets_testing.md) を参照）。

## fast-domain 組み込み apply helper（config_hooks/）

`src/fast_domain/config_hooks/` には、`hook_config()` が内部で呼び出す apply helper が
領域別に配置されています。`config_hook.py` 自体は hook の入口と
fast-domain helper の呼び出しをまとめる薄い orchestration を担当し、
repom 設定では repom の aggregator を呼びます。

```text
src/fast_domain/
├── config_hook.py          # hook_config() の入口。CONFIG_HOOK の指定先
└── config_hooks/
    ├── __init__.py         # 空。再エクスポートは置かない
    ├── ai.py               # apply_ai_env_overrides / apply_ai_external_auth_env_overrides / apply_ai_mount_env_overrides
    ├── auth.py             # apply_auth_rs256_config / apply_auth_env_overrides
    ├── assets.py           # apply_asset_env_overrides
    ├── docker_autostart.py # apply_docker_autostart_env_overrides
    ├── egress.py           # apply_egress_env_overrides
    ├── model.py            # apply_model_settings
    └── server.py           # apply_server_env_overrides
```

### 各 helper の役割

| ファイル | 関数 | 概要 |
|---|---|---|
| `config_hooks/ai.py` | `apply_ai_env_overrides(config)` | `FAST_DOMAIN_AI_ENABLED` を `config.ai.enable` に反映し、続けて `apply_ai_external_auth_env_overrides` を呼ぶ。`config.package_name == "fast_domain"` のときだけ呼ばれる |
| `config_hooks/ai.py` | `apply_ai_external_auth_env_overrides(config)` | `FAST_DOMAIN_AI_EXTERNAL_AUTH_*` を `config.ai.external_auth` に反映する共有 helper。下流 hook も呼び出せるので、parser と変数名は 1 組だけになる。検証はせず、`config.ai` を持たない config では何もしない。`fast_domain.config_hook` から import されるため、module 先頭で `fast_domain.config` / PyJWT / `mcp` を import しない |
| `config_hooks/ai.py` | `apply_ai_mount_env_overrides(config)` | `FAST_DOMAIN_AI_MOUNT_<TOKEN>_EXTERNAL_AUTH_<FIELD>` を `config.ai.mounts` の各 mount の `external_auth` に反映する共有 helper。`config.ai.mounts` を宣言する下流 hook が、リストを設定した後に自分で呼ぶ。`apply_ai_env_overrides` と `fast_domain.config_hook` は呼ばず、これらの変数も読まない（fast-domain の checkout には mount がなく、他 project の変数で `import fast_domain.config` を失敗させないため）。変数名は 1 組、parser は default mount と共有。token が衝突する mount、空の token、宣言済みの mount と field に合わない変数は `ValueError`（`FAST_DOMAIN_AI_MOUNT_` の変数が 1 つも設定されていなければ何も検査しない）。環境変数は mount を作らない。検証はせず、`config.ai` を持たない config では何もしない。module 先頭で `fast_domain.config` / PyJWT / `mcp` を import しない |
| `config_hooks/auth.py` | `apply_auth_rs256_config(config)` | `fast_domain.auth.ops.apply_rs256_key_files()` で RS256 鍵ファイルを読み込み、存在すれば auth 設定を適用する |
| `config_hooks/auth.py` | `apply_auth_env_overrides(config)` | `FAST_DOMAIN_AUTH_SECRET_KEY` / `FAST_DOMAIN_INITIAL_ADMIN_PASSWORD` を環境変数から `config.auth.secret_key` / `config.auth.default_admin_password` に反映する。`config.package_name == "fast_domain"` のときだけ呼ばれる |
| `config_hooks/assets.py` | `apply_asset_env_overrides(config)` | `FAST_DOMAIN_YOUTUBE_API_KEY` / `FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_ENABLED` / `FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_BASE_URL` / `FAST_DOMAIN_EXTERNAL_FETCH_PROXY_REQUIRED` / `FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS` の 5 つを環境変数から上書きする |
| `config_hooks/docker_autostart.py` | `apply_docker_autostart_env_overrides(config)` | Docker auto-start と timeout を環境変数から上書きする |
| `config_hooks/egress.py` | `apply_egress_env_overrides(config)` | `FAST_DOMAIN_EGRESS_{ASSETS,AUTH}_PROXY_URL` / `FAST_DOMAIN_EGRESS_{ASSETS,AUTH}_PROXY_REQUIRED` を環境変数から `config.egress.profiles` に反映する |
| `config_hooks/model.py` | `apply_model_settings(config)` | `model_locations` / `allowed_package_prefixes` / `model_excluded_dirs` を設定する |
| `config_hooks/server.py` | `apply_server_env_overrides(config)` | `FAST_DOMAIN_SERVER_PORT` and `FAST_DOMAIN_UVICORN_*` runtime overrides |

`src/fast_domain/config_hook.py` は `repom.config_hooks.apply_repom_env_overrides(config)` を
import し、`config.package_name == "repom"` の場合にだけ呼び出します。個別 helper の
呼び出しとその順序は repom aggregator が管理します。

### downstream project での構成パターン

設定が増えた場合は、同じ方針で project 側の `config_hooks/` を切り出せます。

```text
src/<project>/
├── config_hook.py          # hook_config() の入口のみ
└── config_hooks/
    ├── __init__.py
    ├── auth.py
    └── assets.py
```

基本ルール:

- `CONFIG_HOOK` の指定先は `<project>.config_hook:hook_config` のまま変えない
- `hook_config()` は orchestrator として実行順序を一手に担う。`config.init()` は hook から呼ばない（`fast_domain.config` が `get_config_from_hook()` の後に実行する）
- `config_hooks/` の helper から `project.config` / `project.config_hook` を import しない（循環防止）
- `__init__.py` は空のままにする（再エクスポートを置かない）
- router path / task package / model location など一覧性が重要な設定は無理に切り出さなくてよい
