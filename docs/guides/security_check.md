# Security Check Guide

`fast_domain.security_check` は、本番デプロイ前に設定を点検するための check の
実行・整形 API です。[Production Guide](./production.md) にある推奨設定を、
コードから機械的に確認するために使います。

fast-domain 自身は、この package を呼び出す invoke task、CLI、route、
lifecycle hook を持ちません。下流 project が自前の script、invoke task、CI
step などから次の関数を呼び、結果の扱い (終了コード、通知など) も決めます。

- built-in check は `get_builtin_security_checks()` で取得します。
- project 固有の check は `config.security_check.check_packages` に package を登録し、
  `get_configured_security_checks()` で取得します。

## 公開 API

```python
from fast_domain.security_check import (
    SecurityCheck,
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    format_security_check_results,
    get_builtin_security_checks,
    get_configured_security_checks,
    pass_result,
    print_security_check_results,
    run_security_check_report,
    run_security_checks,
    warn_result,
)
```

### 型

```python
@dataclass(frozen=True)
class SecurityCheckContext:
    exec_env: str | None
    is_prod: bool
    root_path: Path


@dataclass(frozen=True)
class SecurityCheckResult:
    label: str
    status: str
    detail: str = ""


SecurityCheck = Callable[[SecurityCheckContext], list[SecurityCheckResult]]
```

`SecurityCheck` は `SecurityCheckContext` を受け取り、`SecurityCheckResult` の
list を返す通常の関数です。1 つの check が複数の結果を返しても、何も返さなくても
(`[]`) かまいません。

`is_prod` を決めるのは呼び出し側です。fast-domain の auth 設定と同じ判定
(`exec_env` が `prod` / `production`、前後の空白と大文字小文字は無視) には
`config.auth.is_production_env(config.exec_env)` を使えます。

auth の built-in check (`check_auth_production_safety` / `check_auth_flags` /
`check_auth_tenant_mounts`) は、本番かどうかを `ctx.is_prod` だけで決めます。
auth validator は `exec_env` の文字列で分岐するため、`ctx.is_prod` と
`auth.is_production_env(ctx.exec_env)` が食い違う context は、`ctx.is_prod` に対応する
正規の値 (`True` なら `prod`、`False` なら `dev`) を validator に渡して評価します。
`is_prod=True` かつ `exec_env="dev"` の context は、`exec_env="prod"` と同じ結果になります。

### 結果を作る helper

```python
def pass_result(label: str, detail: str = "") -> SecurityCheckResult
def warn_result(label: str, detail: str = "") -> SecurityCheckResult
def fail_result(label: str, detail: str = "") -> SecurityCheckResult
```

それぞれ `status` が `"PASS"` / `"WARN"` / `"FAIL"` の `SecurityCheckResult` を
返します。`status` は str で、この 3 値以外を入れても型エラーにはなりませんが、
整形時の集計 (`PASS` / `WARN` / `FAIL`) には数えられません。

### 実行と整形

```python
def get_builtin_security_checks() -> tuple[SecurityCheck, ...]

def get_configured_security_checks(cfg: object) -> tuple[SecurityCheck, ...]

def run_security_checks(
    checks: Iterable[SecurityCheck], ctx: SecurityCheckContext
) -> list[SecurityCheckResult]

def format_security_check_results(
    *, exec_env: str | None, is_prod: bool, results: list[SecurityCheckResult]
) -> str

def print_security_check_results(
    *,
    exec_env: str | None,
    is_prod: bool,
    results: list[SecurityCheckResult],
    stream: TextIO | None = None,
) -> None

def run_security_check_report(
    *, context: SecurityCheckContext | None = None, stream: TextIO | None = None
) -> int
```

- `get_builtin_security_checks()`: fast-domain 組み込みの check 18 個を、後述の順序で
  返します。
- `get_configured_security_checks(cfg)`: `cfg.security_check.get_check_packages()` の
  各 package を `importlib.import_module()` で import し、module の
  `SECURITY_CHECKS` 属性の要素を順に集めて返します。built-in は含まれません。
  `cfg` には `fast_domain.config.config` を渡します。
- `run_security_checks(checks, ctx)`: check を渡された順に呼び、結果を連結して
  返します。check が例外を送出しても捕捉しないため、そのまま呼び出し元へ伝わります。
- `format_security_check_results(...)`: 結果を表形式の文字列にします。先頭に空行が
  1 つ付きます。`print_security_check_results(...)` はそれを `print()` します。
- `run_security_check_report(...)`: built-in と project 固有の check を実行し、report を
  出力して `FAIL` がなければ `0`、あれば `1` を返します。`context` を省略すると
  `fast_domain.config.config` から作成します。`stream` は出力先を差し替える場合に使います。

consumer が標準の report と exit code を使う場合、次の 1 回の呼び出しで実行できます。
fast-domain は invoke task や CLI を提供しないため、必要なら consumer 側で終了処理に包みます。

```python
from fast_domain.security_check import run_security_check_report

raise SystemExit(run_security_check_report())
```

## 実行例

```python
from pathlib import Path

from fast_domain.config import config
from fast_domain.security_check import (
    SecurityCheckContext,
    get_builtin_security_checks,
    get_configured_security_checks,
    print_security_check_results,
    run_security_checks,
)

ctx = SecurityCheckContext(
    exec_env=config.exec_env,
    is_prod=config.auth.is_production_env(config.exec_env),
    root_path=Path(config.root_path),
)
checks = (
    *get_builtin_security_checks(),
    *get_configured_security_checks(config),
)
results = run_security_checks(checks, ctx)
print_security_check_results(
    exec_env=ctx.exec_env, is_prod=ctx.is_prod, results=results
)
raise SystemExit(1 if any(result.status == "FAIL" for result in results) else 0)
```

`exec_env="dev"` (本番以外) で実行したときの出力例:

```text
Environment: 'dev' - production-only checks were skipped

Check                                             STATUS  Detail
----------------------------------------------------------------------------------------
EXEC_ENV is a known value                         OK PASS
Database backend is PostgreSQL in production     ! WARN  production-only requirement was skipped
auth production safety                            OK PASS
auth key files                                    OK PASS  RS* key file checks skipped: algorithm is not RS*
auth tenant mount isolation                       OK PASS  no tenant_mounts configured
errorlog.persist_synchronously is disabled        OK PASS
----------------------------------------------------------------------------------------
Result: 5 PASS / 1 WARN / 0 FAIL
```

`FAIL` があっても `run_security_checks()` や `print_security_check_results()` は
例外を送出せず、終了コードも変えません。CI で止めたい場合は、上の例のように
`status == "FAIL"` を呼び出し側で判定してください。`WARN` を失敗扱いにするか
どうかも呼び出し側の方針です。

## 結果の形式

`format_security_check_results()` の出力は次の構成です。

1. `Environment: <exec_env!r> - running production security checks`
   (`is_prod=True`) または `... - production-only checks were skipped`
   (`is_prod=False`)
2. `Check` (48 桁幅) / `STATUS` / `Detail` の見出しと区切り線
3. 結果ごとに 1 行。`STATUS` は `OK PASS` / `! WARN` / `!! FAIL`
4. 区切り線と `Result: <n> PASS / <n> WARN / <n> FAIL`

## built-in check

`get_builtin_security_checks()` が返す順序で並べています。

| check (module) | 内容 | 本番以外 |
|----------------|------|----------|
| `check_exec_env` (`checks.infrastructure`) | `EXEC_ENV` が `dev` / `test` / `prod` / `production` のいずれかであること (前後の空白と大文字小文字は無視) | 実行する |
| `check_postgres_credentials` (`checks.repom`) | PostgreSQL の user が repom 既定でないこと、password が弱くない / 既定でないこと (16 文字未満は `WARN`) | 実行しない |
| `check_production_database_backend` (`checks.repom`) | 本番の `repom.config.config.db_type` が `postgres` (PostgreSQL) であること。本番以外は `WARN` | `WARN` |
| `check_pgadmin` (`checks.repom`) | pgAdmin container が無効であること、pgAdmin の password が既定でないこと | 実行しない |
| `check_redis` (`checks.repom`) | Redis に password が設定されていること (空または空白のみは未設定として `WARN`、弱い既定値は `FAIL`) | 実行しない |
| `check_ai_mcp` (`checks.ai`) | `config.ai.enable` が `False` であること。`True` でも `config.ai.allow_in_production=True` の明示的な opt-in があれば `PASS` とし、detail に mount path と `external_auth` を設定済みかを出す。`config.ai.mounts` の追加 mount もすべて対象で、各 mount (name / path / `external_auth` の有無 / `accept_admin_tokens`) を detail に列挙する (`allow_in_production` は report の判定だけを変え、起動の挙動は変えない。[AI Guide](./ai/README.md#external-idp-auth) を参照) | 実行しない |
| `check_auth_production_safety` (`checks.auth`) | `config.auth.validate_production_safety()` が通ること | 実行する |
| `check_auth_key_files` (`checks.auth`) | RS* 鍵ファイルと `token-secret.key` の配置・権限 ([Auth Guide](./auth/README.md) を参照) | 実行する |
| `check_auth_tenant_mounts` (`checks.auth`) | tenant mount 間で cookie 名や audience などが重複しないこと (本番以外の違反は `WARN`、本番は `FAIL`) | 実行する |
| `check_cors` (`checks.cors`) | credentials 有効時に `*` origin を使わないこと、localhost origin が残っていないこと (`WARN`) | 実行しない |
| `check_sql_echo` (`checks.repom`) | SQLAlchemy echo が無効であること (`WARN`) | 実行しない |
| `check_docker_auto_start_flags` (`checks.infrastructure`) | `arq.redis_docker_auto_start` / `db.postgres_docker_auto_start` が `False` であること | 実行しない |
| `check_docs_disabled` (`checks.infrastructure`) | `docs_url` / `redoc_url` / `openapi_url` が `None` であること | 実行しない |
| `check_auth_flags` (`checks.auth`) | auth 有効、CSRF、secret の presence / byte length、mount audience、cookie security、`allow_user_registration`、公開登録の rate limit (公開登録を許可する mount が 1 つでもあるのに `config.auth.registration_rate_limit_enabled` が `False` だと、`registration rate limit is enabled for public registration` が `FAIL` になる。それ以外は `PASS`)、Google signup profile の状態 (`TenantMount.google` で宣言された profile を含め、router と同じ `resolve_google_signup_profiles()` の結果を、解決後の path で報告する) | 実行しない |
| `check_sensitive_network_flags` (`checks.infrastructure`) | forwarded header trust flag (`login_rate_limit_trust_forwarded_for` は全 peer の header を信頼し uvicorn の `forwarded_allow_ips` を迂回する)、uvicorn `forwarded_allow_ips` の実効値 (`config.uvicorn_forwarded_allow_ips` → `FORWARDED_ALLOW_IPS` → `127.0.0.1`) が全 peer を信頼しないこと (uvicorn と同じくカンマ区切りで読み、`*` と prefix 長 0 の network (`0.0.0.0/0`、`::/0`) は `WARN`。IP address / CIDR として読めない entry も `WARN`。値は `fast_domain.run` 経由の起動にだけ当てはまる)、`assets.external_fetch_allow_private_networks` (`WARN`) | 実行しない |
| `check_screenshot_flag` (`checks.infrastructure`) | `assets.screenshot_enabled` が `False` であること (`WARN`) | 実行しない |
| `check_po_token_provider_base_url` (`checks.infrastructure`) | `assets.youtube_download_po_token_provider_enabled` が真のとき、`assets.youtube_download_po_token_provider_base_url` に userinfo (`user:secret@`) を含まないこと (`FAIL`)。yt-dlp は base URL を command line の extractor 引数でしか受け取れず、userinfo 付きの URL は download が拒否される。detail に URL は出さない ([Assets Configuration](./assets/configuration.md) を参照) | 実行しない |
| `check_errorlog_persist_synchronously` (`checks.errorlog`) | `config.errorlog.persist_synchronously` が `False` であること。`True` だと本番は `FAIL`、本番以外は `WARN` (`fast_domain.testing.synchronous_errorlog_capture` とテスト設定専用の flag で、`config.errorlog.enable` が偽でも報告する。[Error Log Guide](./errorlog.md) を参照) | `WARN` |

「実行しない」の check は `is_prod=False` のとき `[]` を返します。
`check_exec_env` と `check_errorlog_persist_synchronously` は全環境で実行し、database backend check は本番以外で `WARN` を返します。
module はすべて `fast_domain.security_check.checks` 配下です。

built-in check は引数の `cfg` ではなく、`fast_domain.config.config` と
`repom.config.config` のグローバルな設定を読みます。check は import 時ではなく
`get_builtin_security_checks()` 呼び出し時に import されます。

`get_builtin_security_checks()` は auth extra がない環境でも取得できます。auth が無効な
場合、または auth extra が利用できない場合、auth の鍵ファイル・本番安全性・tenant mount
check は `PASS` と skip 理由を返します。auth extra がなくても、他の built-in check は通常どおり
取得・実行できます。

## project 固有の check を登録する

### 1. check を書く

`SecurityCheck` の形の関数を書き、module の `SECURITY_CHECKS` に並べます。
本番のみの check は、built-in と同じく `ctx.is_prod` で早期 return するのが慣例です。

```python
# myapp/security_checks.py
from fast_domain.security_check import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
)


def check_debug_marker(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    if (ctx.root_path / "DEBUG").exists():
        return [fail_result("DEBUG marker file is absent", "remove the DEBUG file")]
    return [pass_result("DEBUG marker file is absent")]


SECURITY_CHECKS = (check_debug_marker,)
```

### 2. `check_packages` に登録する

`config.security_check.check_packages` は `str | list[str] | None` (既定 `None`) です。
`config_hook` の `hook_config()` で設定します。

```python
def hook_config(config):
    config.security_check.check_packages = ["myapp.security_checks"]
    return config
```

カンマ区切りの文字列 (`"myapp.security_checks,other.checks"`) も受け付けます。
`config.security_check.get_check_packages()` が正規化後の list を返します。

### 3. 読み込み時の挙動

- 登録した package は `SECURITY_CHECKS` 属性を持つ module である必要があります。
  package の `__init__.py` に置くか、`check_packages` に module のパス
  (上の例の `myapp.security_checks`) を直接書きます。
- `SECURITY_CHECKS` 属性がない module は、警告なしに何も追加しません。
- import できない package (`ModuleNotFoundError` など) は例外がそのまま伝わります。
- `check_packages` は `config.allowed_package_prefixes` の検証を受けません。router
  のようにプレフィックスを許可リストに追加する必要はありません。
- 読み込みは `get_configured_security_checks(config)` を呼んだ時点で行われます。
  `run_security_checks()` の前に built-in と並べて渡すだけで、順序は渡した順です。

## 関連

- [Production Guide](./production.md)
- [Auth Guide](./auth/README.md) (`check_auth_key_files` の詳細)
- [Config Hook Guide](./config_hook.md)
- 実装: `src/fast_domain/security_check/`
- テスト: `tests/unit_tests/test_security_check.py`
