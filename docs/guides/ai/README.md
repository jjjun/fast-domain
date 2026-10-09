# AI (MCP) ガイド

`ai` feature は、AI エージェント（Claude Code や下流の mine-py エージェントなど）が
タスク実行履歴をツール経由で調査できるようにする統合レイヤーです。
ツールレジストリとサーバコアは transport 非依存で、fast-domain は現在 2 つの
transport を提供します。

- **streamable HTTP**: FastAPI アプリ内にインプロセスで `config.ai.mount_path`
  （既定 `/mcp`）に mount。リモート/共有のサービス公開向け。
- **stdio**: `fast-domain-mcp` console script によるローカル専用エージェント向けの
  スタンドアロン transport。アプリ起動不要で、ローカルのタスクログ DB に直結する。

組み込みツールは読み取り専用で、既存の repom セッション管理・config_hook 解決を
再利用します（別プロセスのサービスを立てない）。

## 設定 (`config.ai`)

```python
@dataclass
class AiConfig:
    enable: bool = False
    router_path: str = "fast_domain.ai.api"
    mount_path: str = "/mcp"
    tool_packages: list[str] = field(default_factory=list)
    expose_builtin_task_log_tools: bool = True
    expose_builtin_error_log_tools: bool = True
```

| フィールド | 意味 |
|---|---|
| `enable` | HTTP mount の有効/無効。`config.ai.enable == True` で mount される。**stdio entrypoint は gate しない** |
| `router_path` | Feature Declaration の動的 router 解決先（`fast_domain.ai.api`） |
| `mount_path` | MCP ASGI アプリ（streamable HTTP）の mount パス（既定 `/mcp`） |
| `tool_packages` | 下流リポジトリが追加するツールパッケージ（import 副作用で登録） |
| `expose_builtin_task_log_tools` | 組み込みのタスクログツールを登録するか |
| `expose_builtin_error_log_tools` | 組み込みのエラーログツールを登録するか。`config.errorlog.enable` も真のときだけ登録される |

`config.ai.enable = True` のとき、`config.get_router_paths()` に
`fast_domain.ai.api` が含まれ、アプリ起動時の lifecycle hook
（`ai_lifespan`）が次を行います。

1. `config.validate_http_security()` を呼び、auth が使えない構成なら起動を失敗させる
2. `expose_builtin_task_log_tools` が真なら組み込みのタスクログツールを登録。
   `expose_builtin_error_log_tools` と `config.errorlog.enable` がどちらも真なら
   組み込みのエラーログツールも登録
3. `tool_packages` の各パッケージを import して下流ツールを登録
4. auth でガードした MCP ASGI アプリを `mount_path` に mount
5. MCP セッションマネージャ（streamable HTTP のタスクグループ）を起動

## アーキテクチャ

```
fast_domain/ai/
├── config.py            # AiConfig
├── registry.py          # @mcp_tool デコレータ + モジュールレベルのレジストリ
├── server.py            # transport 非依存の MCP server 構築 + streamable HTTP ASGI/session
├── stdio.py             # ローカル専用のスタンドアロン stdio runner
├── api/
│   ├── __init__.py      # ツール登録 + mount + ai_lifespan のオーケストレーション
│   └── auth_guard.py    # mount に REST 同等の auth を適用する ASGI ガード（HTTP mount 専用）
└── tools/
    ├── task_logs.py     # 組み込みの読み取り専用タスクログツール
    └── error_logs.py    # 組み込みの読み取り専用エラーログツール
```

- **registry.py**: `ToolDefinition`（name / description / input_schema / handler）と
  `@mcp_tool(...)` を提供。登録は name をキーにした冪等更新（再 import で重複しない）。
  MCP ライブラリに依存しない。
- **server.py**: レジストリを low-level MCP `Server` にブリッジする。`build_mcp_server()`
  は transport 非依存で、HTTP は `StreamableHTTPSessionManager` に、stdio は SDK の
  stdio transport に同じ server を載せる。sync ハンドラはワーカースレッドへ退避し、
  ブロッキング DB 処理がイベントループを止めないようにする。
- **api/auth_guard.py**: FastAPI の `Depends` は ASGI `Mount` には効かないため、
  **HTTP mount のみ** を ASGI ガードで保護。REST のタスク系エンドポイントと同じ
  `admin` ロールを要求し、同じ JWT strategy / user manager を再利用する。
  `config.auth.enable` が偽のときは 503 `Authentication is unavailable` を返し、
  匿名リクエストを子 ASGI アプリへ通さない（`setup_ai_feature` が
  `config.validate_http_security()` を呼ぶため、auth 無効のままでは mount 自体も失敗する。
  [Authentication Requirement](#authentication-requirement) 参照）。
- **stdio.py**: 同じレジストリと `build_mcp_server()` を SDK の stdio transport で
  実行する。FastAPI/ASGI には依存しない。

## ツールは presentation adapter

MCP ツールは薄い presentation adapter です。リポジトリへ直接アクセスせず、
既存の invoke リポジトリ層（`TaskLogRepository` + `TaskLogFilterParams`）に委譲し、
既存の `TaskLog.to_dict()` シリアライズをそのまま返します。これにより
フィルタ・シリアライズのロジックを REST と MCP で重複させません。

### 組み込みの読み取り専用タスクログツール

- `list_task_logs`: REST のタスクログ一覧と同じフィルタ意味論
  （タスク名・status・error_only・完全一致除外・ワイルドカードパターン除外・ページング）。
- `get_task_log`: id 指定で 1 件取得。既定では `safe_task_log_view` の
  agent-safe な view を返し、`message` や `option_json["traceback"]` などの生の内容は
  含まない。`include_raw=true` を渡したときだけ、隔離ラッパー付きの生データを
  `raw` に追加で返す（[Safe log investigation](#safe-log-investigation) 参照）。
- `summarize_task_log_failures`: 任意のタスク名フィルタと時間/件数ウィンドウで、
  `status` と `error_type` 別に件数を集計（ノイジーなタスク群のトリアージ用）。
- `list_task_health`: API 有効なタスクと追跡対象のスケジュール済み（cron / random）
  タスクについて、タスクメタデータと直近の `TaskLog` 集計を結合した 1 行の
  ヘルスロールアップを返す。各行には `api_enabled` も含まれる。`get_task_log` で
  個別に掘り下げる前のトリアージ用。

### 組み込みの読み取り専用エラーログツール

`config.ai.expose_builtin_error_log_tools` と `config.errorlog.enable` が
どちらも真のときだけ登録されます（`tools/error_logs.py`）。

- `list_error_logs`: `source` / `kind` / ステータスコード範囲 / 時間ウィンドウで絞り込んだ
  最近のエラーを、ログ本文を含まない構造化 view で返す。
- `get_error_log`: id 指定で 1 件取得。`include_raw=true` のときだけ隔離済みの
  生データを `raw` に返す。
- `summarize_errors`: 直近のエラーを信頼できるフィールド（`source` / `kind` /
  route template など）で集計する。

ミューテーション系ツール（再実行など）と mine-py 固有ツールは本 feature の対象外です。

## stdio transport（ローカルエージェント）

タスクログが存在するホスト上で、オペレータがローカルに MCP クライアントを動かす
ケースでは stdio entrypoint を使います。

```bash
uv run fast-domain-mcp
```

codex の MCP サーバ設定例:

```json
{
  "command": "uv",
  "args": ["run", "fast-domain-mcp"],
  "env": {
    "CONFIG_HOOK": "mine_py.config_hook:hook_config"
  }
}
```

`env` は fast-domain 自身では省略可能です。下流プロジェクトは `CONFIG_HOOK` を
設定することで、自分の hook で `config.ai.tool_packages` を構成し、fast-domain を
fork せずにプロジェクト固有ツールを登録できます。

stdio プロセスは **ローカル信頼境界の内側** です。オペレータがプロジェクトディレクトリ
内で自分の OS 権限で明示的に起動するため、admin JWT ガードは使わず、
`config.ai.enable = True` も要求しません（プロセス起動自体が opt-in）。一方で
`config.ai.expose_builtin_task_log_tools` / `config.ai.expose_builtin_error_log_tools`
（エラーログツールは `config.errorlog.enable` も真のとき）と
`config.ai.tool_packages` は引き続き尊重します。

DB 選択は既存の fast-domain/repom の設定経路を使います。`fast_domain.config` を
import した時点で `CONFIG_HOOK` と `config.init()` が適用されます。`REPOM_DATABASE_URL`
/ `DB_TYPE` / `SQLITE_DB_PATH` / `SQLITE_DB_FILE` などの runtime override は
`docs/guides/config_hook.md` を参照してください。

## 下流リポジトリ（mine-py）からのツール追加

mine-py は fast-domain を fork せずに、`config_hook` で `config.ai.tool_packages` を
設定するだけで独自ツールを追加できます。`assets.task_packages` の動的解決と同じ考え方です。
この discovery 経路は HTTP / stdio の両 transport で共通です。

### 最小手順

1. 下流リポジトリに MCP ツール用 package を作る。
2. `config_hook` で `config.ai.tool_packages` にその package を追加する。
3. package import 時に `@mcp_tool(...)` が実行されるよう、`__init__.py` か配下 module で
   ツール定義を import する。
4. ローカルエージェント向けは `uv run fast-domain-mcp`、共有公開向けは
   `config.ai.enable = True` による HTTP mount を使う。
5. ツール handler は既存の service / repository / task API に委譲し、MCP 固有の
   presentation adapter に留める。

推奨構成:

```text
mine_py/
├── config_hook.py
└── ai_tools/
    ├── __init__.py
    ├── task_logs.py      # 任意: fast-domain 組み込みツールを補助する mine-py 固有ツール
    └── domain_tools.py   # 任意: mine-py の domain service に委譲するツール
```

`config_hook` では、HTTP mount を使う場合だけ `config.ai.enable = True` が必要です。
stdio は `fast-domain-mcp` プロセスを明示起動すること自体が opt-in なので、
`config.ai.enable` では gate されません。ただし stdio でも `tool_packages` と
`expose_builtin_task_log_tools` は同じように読まれます。

```python
# mine-py の config_hook
def hook_config(config):
    config.ai.enable = True
    config.ai.tool_packages = ["mine_py.ai_tools"]
    return config
```

`tool_packages` は package import の副作用で登録します。複数 module に分ける場合は、
`__init__.py` から import しておきます。

```python
# mine_py/ai_tools/__init__.py
from . import domain_tools  # noqa: F401
from . import task_logs  # noqa: F401
```

```python
# mine_py/ai_tools/domain_tools.py
from fast_domain.ai.registry import mcp_tool

@mcp_tool(
    name="mine_py_get_item_summary",
    description="Return a compact summary for a mine-py item.",
    input_schema={
        "type": "object",
        "properties": {
            "item_id": {"type": "integer", "description": "Target item id."},
        },
        "required": ["item_id"],
        "additionalProperties": False,
    },
)
def get_item_summary(arguments: dict) -> dict:
    item_id = int(arguments["item_id"])
    # Delegate to mine-py service/repository code here.
    return {
        "item_id": item_id,
        "summary": "...",
    }
```

### ツール設計ルール

- `name` は下流リポジトリ内で一意にし、衝突を避けるため `mine_py_...` のような prefix を使う。
- `input_schema` は JSON Schema object として書き、`required` と
  `additionalProperties: False` を明示する。
- handler の引数は `dict`、戻り値は JSON 化できる `dict` にする。
  `datetime` や `Decimal` は server bridge が JSON-safe に変換するが、公開 contract としては
  string / number / boolean / array / object に寄せる。
- DB や外部状態に触る処理は既存の service / repository に委譲し、MCP handler 内で
  REST と別の business logic を再実装しない。
- ローカル専用の stdio は admin JWT を要求しない。破壊的なミューテーション系ツールを
  追加する場合は、下流リポジトリ側で明示的な安全策と運用ルールを設計する。

### 動作確認

下流リポジトリでは、まず `CONFIG_HOOK` つきで stdio server が起動できることを確認します。

```bash
CONFIG_HOOK=mine_py.config_hook:hook_config uv run fast-domain-mcp
```

PowerShell では次のように指定します。

```powershell
$env:CONFIG_HOOK = "mine_py.config_hook:hook_config"
uv run fast-domain-mcp
```

Codex などの MCP client から使う場合は、クライアント設定の `env.CONFIG_HOOK` に
下流リポジトリの hook を指定し、client 側の `list_tools` で追加 tool が見えることを
確認します。HTTP mount を使う場合は `config.ai.enable = True` にしたうえでアプリを起動し、
`config.ai.mount_path`（既定 `/mcp`）に admin 権限で接続します。

### 下流リポジトリ側のテスト観点

- Unit: `mine_py.ai_tools` を import した後、`fast_domain.ai.registry.get_tool()` で
  期待する tool が登録されること。
- Unit: handler 関数を直接呼び、入力 dict から既存 service / repository へ正しく委譲すること。
- Integration: `CONFIG_HOOK` 適用後に `config.ai.get_tool_packages()` が期待する package を返すこと。
- MCP smoke: in-memory MCP client/server か実 MCP client で `list_tools` と主要 tool call が通ること。

## 依存関係

MCP サーバライブラリは公式の `mcp` Python SDK を採用し、オプションの extra
`ai` の下にピン留めしています（AI を使わないインストールを軽量に保つため）。
HTTP mount でも `fast-domain-mcp` でも、この extra のインストールが前提です。

```bash
pip install fast-domain[ai]
```

fast-domain の checkout で開発・テストする場合は、素の `uv sync` や
`uv sync --extra ai` ではなく `uv sync --all-extras --dev` を使います
（[テスト](#テスト) 参照）。extra ごとのインストール手順は
[Installation Extras](../installation.md) を参照してください。

## テスト

- Unit: レジストリの冪等性、`@mcp_tool` が期待どおりの `ToolDefinition` を返すこと、
  組み込みツールが REST と同じシリアライズ形を返すこと（`TaskLog.to_dict()` とのパリティ）。
  transport 非依存のサーバコアは、サブプロセスを立てずに in-memory MCP ストリームで
  検証する。`tests/unit_tests/ai/`
- Integration: `config.ai.enable=True` で `mount_path` に mount されること、
  auth enforcement（未認証は 401、非 admin は 403、admin は 200）、
  `tool_packages` の import によって下流ツールがレジストリに現れること。
  `tests/integration_tests/ai/`

ai/MCP テストは optional な `ai` extra（`mcp`）が必要です。dev グループには
`mcp` を含めていないため、まず extra を導入してから実行します。extra 未導入の
通常 checkout では、`mcp` を import する ai テストモジュールは自動 skip され、
フルスイートの collection は green のままになります。

```bash
# 全 extra を導入（初回のみ。`uv sync --extra ai` は他の extra を外すため使わない）
uv sync --all-extras --dev

# ai/MCP テストを実行
uv run pytest tests/unit_tests/ai tests/integration_tests/ai
```

## 関連

- [Feature Declaration Guide](../feature/feature_declaration_guide.md)
- [Config Hook Guide](../config_hook.md)
- [Tracked Task](../invoke/tracked_task.md)
- [Repository Pattern Guide](../repository_pattern_guide.md)

## Authentication Requirement

The HTTP MCP mount is always admin-only. Enabling `config.ai.enable=True`
requires working fast-domain authentication: auth must be enabled, JWT key
material must be configured, and Bearer or Cookie transport must be enabled.
Otherwise application assembly fails and `/mcp` is not mounted. The MCP guard
never forwards an anonymous request to the child ASGI app.
The mount rejects WebSocket upgrades; only the HTTP methods of the Streamable
HTTP transport are served.

## Safe log investigation

The task-log and error-log reading tools return structured, agent-safe views by
default. They omit log messages, tracebacks, task options, error contexts, and
concrete request paths; instead they return text profiles and parsed traceback
locations. Error-log results expose the trusted route template as
`route_template`.

This is a breaking output-shape change. A consumer that needs the previous
content must call a single-log fetch with `include_raw=true`; raw values are
returned in nonce-delimited quarantine wrappers and must be treated as untrusted
log data. Secret redaction and instruction neutralisation are separate controls:
`fast_domain.redaction` removes secrets, while `fast_domain.agent_safe`
quarantines third-party instructions.

The views these tools return are not MCP-only: `fast_domain.errorlog.views`
and `fast_domain.invoke.views` hold the same presentation functions as
importable, transport-independent functions, and
`fast_domain.errorlog.triage` adds a projection-only grouped summary that
never loads `message`/`traceback` into the process. See
[Error Log Guide](../errorlog.md#agent-safe-views-importable) and
[Invoke Guide](../invoke/README.md#agent-safe-tasklog-views-importable).
