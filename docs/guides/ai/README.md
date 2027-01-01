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
    external_auth: McpExternalAuthConfig | None = None
    allow_in_production: bool = False
    mounts: list[McpMount] = field(default_factory=list)
    tool_image_max_bytes: int = 1024 * 1024
    instructions: str | None = None
    tool_result_text: str = "indented"
    server_factory: str | None = None
```

| フィールド | 意味 |
|---|---|
| `enable` | HTTP mount の有効/無効。`config.ai.enable == True` で mount される。**stdio entrypoint は gate しない** |
| `router_path` | `enable` が真のときに `config.get_router_paths()` に加わる package 名（既定 `fast_domain.ai.api`）。ai package は router を定義しないので、この設定は現在、MCP の mount に影響しない。値を変えても、mount は移動も無効化もされない（mount の場所は `mount_path`、有効と無効は `enable` で決まる）。ただし、この値の package は router discovery が import するので、import できない package や `config.allowed_package_prefixes` の範囲外の package を指定すると、discovery の失敗になる（`config.discovery_strict` が偽なら ERROR ログを出してその package を読み飛ばし、真なら `DiscoveryStrictError` で起動が失敗する） |
| `mount_path` | MCP ASGI アプリ（streamable HTTP）の mount パス（既定 `/mcp`） |
| `tool_packages` | 下流リポジトリが追加するツールパッケージ（import 副作用で登録） |
| `expose_builtin_task_log_tools` | 組み込みのタスクログツールを登録するか |
| `expose_builtin_error_log_tools` | 組み込みのエラーログツールを登録するか。`config.errorlog.enable` も真のときだけ登録される |
| `external_auth` | 外部 IdP の access token を HTTP mount で受け付ける設定（`McpExternalAuthConfig`）。既定の `None` では挙動は何も変わらない。[External IdP auth](#external-idp-auth) 参照 |
| `allow_in_production` | 本番で HTTP mount を有効にする明示的な opt-in。`check_ai_mcp` の判定だけを変え、起動の挙動は変えない（[Security Check Guide](../security_check.md) 参照）。`mounts` の全 mount にも及ぶ |
| `mounts` | `mount_path` の mount とは別に、下流が自分で組み立てる MCP mount（`McpMount`）の一覧。各 mount は自分の `external_auth` と `app_factory` を持つ。既定の空リストでは何も変わらない。[Extra MCP mounts](#extra-mcp-mounts) 参照 |
| `tool_image_max_bytes` | tool の結果 1 つが持てる画像の合計バイト数（base64 にする前）。既定 1 MiB。超えた結果は tool error になる。画像を返さない tool には関係しない。0 以下にすると、どの画像も返せない。整数でない値（文字列、`None`、小数、`bool`）では起動が失敗する。[画像を返す](#画像を返す) 参照 |
| `instructions` | 既定の mount の MCP server が client に渡す案内（MCP の `instructions`）。既定の `None` では何も渡さない。stdio でも同じ。[Server の案内](#server-の案内instructions) 参照 |
| `tool_result_text` | dict の結果の JSON text の書き方。既定の `"indented"` は今までどおり（`indent=2`、非 ASCII は `\uXXXX`）。`"compact"` は空白なし・文字はそのまま。`structuredContent` は変わらない。[結果の text の書き方](#結果の-text-の書き方) 参照 |
| `server_factory` | 既定の mount と stdio の server を組み立てる関数（`"package.module:function"`。引数なし）。既定の `None` では、`@mcp_tool` で登録した tool を出す。[まとまりと窓口の組み立て](#まとまりtoolsetと窓口の組み立て) 参照 |

`config.ai.enable = True` のとき、`load_lifecycle_hooks()`（`src/fast_domain/__init__.py`）が
`fast_domain.ai.api` の `ai_lifespan` を lifecycle hook として登録します。MCP の mount を行うのは、
router discovery ではなく、この `ai_lifespan` です。`config.get_router_paths()` には
`config.ai.router_path` の値（既定 `fast_domain.ai.api`）も加わりますが、ai package は router を
定義しないので、そこから登録される router はありません。`config.ai.router_path` を変えても、
mount は移動も無効化もされません。ただし、この値の package は router discovery が import します。
import できない package や `config.allowed_package_prefixes` の範囲外の package を指定すると、
discovery の失敗になります。`config.discovery_strict` が偽なら ERROR ログを出してその package を
読み飛ばし、真なら `DiscoveryStrictError` で起動が失敗します。

アプリの起動時に、`ai_lifespan` は次を行います。

1. `config.validate_http_security()` を呼び、auth が使えない構成なら起動を失敗させる。
   続けて `config.ai.instructions`、`config.ai.tool_result_text`、`config.ai.tool_image_max_bytes`、`config.ai.server_factory` の形、`config.ai.external_auth`（設定されていれば）と `config.ai.mounts`（空でなければ
   全 mount をまとめて）を検証し、不正なら起動を失敗させる。ここまでは何も登録しない
2. `expose_builtin_task_log_tools` が真なら組み込みのタスクログツールを登録。
   `expose_builtin_error_log_tools` と `config.errorlog.enable` がどちらも真なら
   組み込みのエラーログツールも登録
3. `tool_packages` の各パッケージを import して下流ツールを登録
4. auth でガードした MCP ASGI アプリを `mount_path` に mount。`external_auth` が
   設定されていれば、protected resource metadata の route も登録する
5. `mounts` の各 mount を自分のガードで mount する。その mount に `external_auth` が
   あれば、protected resource metadata の route も登録する
6. 各 mount の `app_factory` を全て呼ぶ（失敗した時点で起動を失敗させる。まだ何も起動していない）
7. 既定の mount の server を組み立て（`server_factory` があれば、それを呼ぶ）、その MCP
   セッションマネージャ（streamable HTTP のタスクグループ。どちらも起動ごとに新しく作る）を
   起動し、続けて各 mount の lifespan に入る（終了時は逆順に抜け、既定の
   mount が最後）。既定の mount も `mounts` の mount と同じ登録・起動の関数を通る

## アーキテクチャ

```
fast_domain/ai/
├── config.py            # AiConfig, McpExternalAuthConfig, McpMount
├── entry.py             # まとまりから server を組み立てる（Part / build_server / build_entry）
├── factories.py         # 設定が "package.module:function" で名指す factory の読み込みと呼び出し
├── principal.py         # McpPrincipal（ガードがマウント先アプリへ渡す呼び出し元）
├── registry.py          # @mcp_tool / @mcp_resource デコレータ + モジュールレベルのレジストリ
├── server.py            # transport 非依存の MCP server 構築 + 既定 mount の streamable HTTP ASGI app/lifespan の factory
├── startup.py           # transport 非依存の起動処理（設定の検査 `validate_server_settings` とツール登録 `register_ai_tools`。HTTP mount と stdio が共有）
├── stdio.py             # ローカル専用のスタンドアロン stdio runner
├── toolset.py           # ツールと資源のまとまり（Toolset）。MCP ライブラリに依存しない
├── api/
│   ├── __init__.py      # ツール登録 + 既定 mount の登録 + ai_lifespan のオーケストレーション
│   ├── auth_guard.py    # mount に REST 同等の auth を適用する ASGI ガード（HTTP mount 専用）
│   ├── external_auth.py # 外部 IdP の JWT access token 検証（PyJWT、HTTP 経路から遅延 import）
│   ├── guard_log.py     # ガードと transport ログが共有するログ helper（logger 名は `fast_domain.ai.api.auth_guard`）
│   ├── mount_validation.py # `config.ai.mounts` の検証（設定だけを見る純粋な関数。起動時の `validate_mounts` と `ai.doctor` の `mount_problems`）
│   ├── mounts.py        # 追加 mount の factory の呼び出しと、既定 mount と共通の登録・起動
│   ├── protected_resource.py # RFC 9728 metadata route と WWW-Authenticate の組み立て
│   ├── responses.py     # ガードの拒否と停止中の mount の 503 が共有する JSON 応答の送信
│   └── transport_log.py # MCP transport が返した 4xx の理由をログに 1 行出す
├── ops/
│   └── doctor/          # `ai.doctor` の診断（読み取り専用）
│       ├── __init__.py  # `run_ai_doctor`（検査を順に実行）と HTTP client の組み立て
│       ├── common.py    # 1 回の実行が検査する対象（`DoctorRun`）と共通 helper
│       ├── configuration.py # 設定の検査（mount、external_auth、本番 opt-in、public paths）
│       ├── idp.py       # IdP の検査（discovery document、JWKS）
│       ├── server.py    # このサーバー（`--base-url`）の metadata route と challenge の検査
│       └── exposure.py  # 公開範囲の検査（`--base-url`）
├── tasks/
│   └── ai.py            # invoke タスク `ai.doctor`
└── tools/
    ├── task_logs.py     # 組み込みの読み取り専用タスクログツール
    └── error_logs.py    # 組み込みの読み取り専用エラーログツール
```

- **registry.py**: `ToolDefinition`（name / description / input_schema / handler / meta /
  title / annotations）と `@mcp_tool(...)` を提供。登録は name をキーにした冪等更新
  （再 import で重複しない）。tool の印は `ToolAnnotations`
  （[ツールの印と表示名](#ツールの印と表示名annotations--title) 参照）。
  画像や `_meta` を返す handler のための `ToolResult` / `ToolImage`、MCP Apps の画面などの
  資源を登録する `ResourceDefinition` と `@mcp_resource(...)` もここにある（ただの dataclass）。
  MCP ライブラリに依存しない。
- **server.py**: レジストリを low-level MCP `Server` にブリッジする。`build_mcp_server()`
  は transport 非依存で、HTTP は `StreamableHTTPSessionManager` に、stdio は SDK の
  stdio transport に同じ server を載せる。sync ハンドラはワーカースレッドへ退避し、
  ブロッキング DB 処理がイベントループを止めないようにする。`mcp` 2.x は引数の
  `inputSchema` 検証も、ハンドラ例外の error result 化も行わないため、どちらも
  `server.py` が行う（[依存関係](#依存関係) 参照）。既定の mount の app と lifespan は
  `create_default_mount()` が返す（`mounts` の `app_factory` と同じ
  `(asgi_app, lifespan)` の形。`StreamableHTTPSessionManager` は 1 度しか `run()` できないため、
  起動ごとに新しいマネージャを作る）。`server.py` はプロセス全体のマネージャを持たない。
  載せる server は `build_default_server()` が決める（`build_mcp_server()` か、
  `config.ai.server_factory` の戻り値）。stdio も同じ関数を使う。
- **toolset.py / entry.py**: `@mcp_tool` のレジストリとは別の、まとまりごとの登録と、それを
  選んで server にする組み立て役（[まとまりと窓口の組み立て](#まとまりtoolsetと窓口の組み立て)
  参照）。`toolset.py` は `mcp` も HTTP の部品も import しない。`entry.py` は、
  `input_schema` を手で書いた tool を `server.py` の関数で動かし、型から schema を作る tool と
  資源を SDK の `MCPServer` に任せる。
- **api/auth_guard.py**: FastAPI の `Depends` は ASGI `Mount` には効かないため、
  **HTTP mount のみ** を ASGI ガードで保護。REST のタスク系エンドポイントと同じ
  `admin` ロールを要求し、同じ JWT strategy / user manager を再利用する。
  `config.auth.enable` が偽のときは 503 `Authentication is unavailable` を返し、
  匿名リクエストを子 ASGI アプリへ通さない（`setup_ai_feature` が
  `config.validate_http_security()` を呼ぶため、auth 無効のままでは mount 自体も失敗する。
  [Authentication Requirement](#authentication-requirement) 参照）。
- **api/external_auth.py / api/protected_resource.py**: `external_auth` 設定時だけ使われる、
  外部 IdP の token 検証と RFC 9728 metadata。署名鍵の取得とキャッシュは
  `fast_domain/auth/jwks_cache.py`（Google ID token 検証と共有）。詳細は
  [External IdP auth](#external-idp-auth) 参照。
- **stdio.py**: 既定の mount と同じ server（`build_default_server()`）を SDK の stdio transport で
  実行する。FastAPI アプリも HTTP の guard も動かさず、`fast_domain.ai.api` も
  import しない。ツールの登録（`register_ai_tools`）と設定の検査
  （`validate_server_settings`）は HTTP mount と同じ `startup.py` の関数を使う。

## ツールは presentation adapter

MCP ツールは薄い presentation adapter です。絞り込みは既存の invoke リポジトリ層
（`TaskLogRepository` + `TaskLogFilterParams`）に委譲するので、フィルタのロジックを
REST と MCP で重複させません。

返す形は REST と同じではありません。REST のタスクログ endpoint は `message` と
`option_json` を含む `TaskLog.to_dict()` の内容を返しますが、タスクログを返すツール
（`list_task_logs` と `get_task_log`）は、`fast_domain.invoke.views` の
`safe_task_log_view(log)` が作る agent-safe な view を返します。この view は `message` と
`option_json` を含まず、代わりに `message_profile`、`option_json_profile`、
`traceback_profile`、`traceback_frames` を持ちます（[Safe log investigation](#safe-log-investigation)
参照）。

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

4 つとも、読むだけの印（`fast_domain.ai.tools.READS_LOGS`。`readOnlyHint` が真、
`destructiveHint` と `openWorldHint` が偽）が付いています。client は確認なしで呼ぶことが
あるので、`include_raw=true` の生データの歯止めを client の確認に頼らないでください
（[ツールの印と表示名](#ツールの印と表示名annotations--title) 参照）。

### 組み込みの読み取り専用エラーログツール

`config.ai.expose_builtin_error_log_tools` と `config.errorlog.enable` が
どちらも真のときだけ登録されます（`tools/error_logs.py`）。

- `list_error_logs`: `source` / `kind` / ステータスコード範囲 / 時間ウィンドウで絞り込んだ
  最近のエラーを、ログ本文を含まない構造化 view で返す。
- `get_error_log`: id 指定で 1 件取得。`include_raw=true` のときだけ隔離済みの
  生データを `raw` に返す。
- `summarize_errors`: 直近のエラーを信頼できるフィールド（`source` / `kind` /
  route template など）で集計する。

3 つとも、タスクログツールと同じ読むだけの印が付いています。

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
（エラーログツールは `config.errorlog.enable` も真のとき）、
`config.ai.tool_packages`、`config.ai.server_factory` は引き続き尊重します。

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
`config.ai.enable` では gate されません。ただし stdio でも `tool_packages`、
`expose_builtin_task_log_tools`、`expose_builtin_error_log_tools` は同じように読まれます。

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
from fast_domain.ai.registry import ToolAnnotations, mcp_tool

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, open_world_hint=False
)

@mcp_tool(
    name="mine_py_get_item_summary",
    title="Item summary",
    description="Return a compact summary for a mine-py item.",
    input_schema={
        "type": "object",
        "properties": {
            "item_id": {"type": "integer", "description": "Target item id."},
        },
        "required": ["item_id"],
        "additionalProperties": False,
    },
    annotations=READ_ONLY,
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
- 画像を返すとき（[画像を返す](#画像を返す)）と、画面に渡す `_meta` を返すとき
  （[画面を出す](#画面を出すmcp-apps)）だけ、`dict` の代わりに `ToolResult` を返す。
  handler が MCP の型（`CallToolResult`、`ImageContent` など）を組み立てることはしない。
- DB や外部状態に触る処理は既存の service / repository に委譲し、MCP handler 内で
  REST と別の business logic を再実装しない。
- ローカル専用の stdio は admin JWT を要求しない。破壊的なミューテーション系ツールを
  追加する場合は、下流リポジトリ側で明示的な安全策と運用ルールを設計する。

### ツールの印と表示名（annotations / title）

`@mcp_tool` の `annotations` には、その tool が環境に何をするかの印（MCP の
`ToolAnnotations`）を、`title` には、人に見せる表示名を書けます。どちらも `tools/list` で
client に渡ります。書き方は [最小手順](#最小手順) の例のとおりで、印は定数にして
使い回せます。

| `ToolAnnotations` の項目 | `tools/list` での名前 | `True` の意味 | 送らないときの MCP の既定 |
|---|---|---|---|
| `read_only_hint`（必須） | `readOnlyHint` | 環境を変えない | `false` |
| `destructive_hint` | `destructiveHint` | 消す・上書きすることがある（`False` は、足すだけ） | `true` |
| `idempotent_hint` | `idempotentHint` | 同じ引数で繰り返し呼んでも、それ以上は何も変わらない | `false` |
| `open_world_hint` | `openWorldHint` | 相手の決まっていない外の世界に触れる（web 検索など。`False` は、自分の DB のように相手が決まっている） | `true` |

- `destructive_hint` と `idempotent_hint` が意味を持つのは、`read_only_hint=False` のときだけ。
- 書かなければ、今までと同じ一覧になる（`annotations` も `title` も、キーごと出ない）。
  書かない項目（`None`）も出ない。警告は出ないので、付け忘れは下流のテストで確かめる。
- `title` は、一覧の tool の直下の `title` に入る（`annotations.title` ではない）。client が
  呼ぶときの名前は、今までどおり `name`。
- 印は client への目安で、認可でも、server の確かめでもない。印と違う動きをする tool を、
  fast-domain は見つけも止めもしない。使ってよい人と引数の確かめは、今までどおり guard と
  handler で行う。
- 確認を出すかどうかは client が決める。ChatGPT は、`readOnlyHint` のない tool を書き込みとして
  扱い、書き込みの前には、既定で利用者に確認を求める（OpenAI の説明。2026-12-22 に確認）。
  `true` なら確認が出ない、とまでは書かれていない。
- 読むだけの印を付けると、client の確認が減ることがある。確認を、データの持ち出しの歯止めと
  数えない。確認がなくても渡してよいデータだけを返す。
- 登録した tool の印なので、`build_mcp_server()` の server（既定の mount と stdio）に効く。
  `config.ai.mounts` の mount が自分で組み立てた server には及ばない。
- 変えたら、アプリを起動し直し、client の側で tool の一覧を読み直す。

`read_only_hint` は、実際の動きに合わせて決めます。

- OpenAI の決まりでは、`readOnlyHint: true` は、環境を変えない取得・計算・下見の tool。成果物の
  保存、状態を持つ仕事の開始、作業のキュー入れは `false`。
- 呼び出しの時間や回数だけの記録（計測）を書き込みに数えるかは、公式に決まりがないので、下流が
  決める。読んだ結果を残して次の答えに使う tool は、`False` にする。

書き間違いは、tool を定義したとき（ふつうは `tool_packages` の import のとき）に例外になり、
その tool は登録されず、起動が失敗します。

| 書き方 | 例外 |
|---|---|
| `ToolAnnotations` に `read_only_hint` がない、または知らない項目がある | `TypeError`（Python の引数の誤り） |
| 印の値が `bool` でない | `TypeError`: `ToolAnnotations.<項目> must be a bool or None, got <型名>`（`read_only_hint` は `must be a bool`） |
| `read_only_hint=True` と `destructive_hint=True` の組 | `ValueError`: `ToolAnnotations: read_only_hint=True contradicts destructive_hint=True` |
| `annotations` が dict や、SDK の `mcp.types.ToolAnnotations` | `TypeError`: `MCP tool '<name>': annotations must be a fast_domain.ai.registry.ToolAnnotations or None, got <型名>` |
| `title` が空、空白だけ、または文字列でない | `ValueError`: `MCP tool '<name>': title must be a non-empty string or None` |

### Server の案内（instructions）

MCP server は、tool ごとの description とは別に、server 全体についての text を 1 つ
client に渡せます（何のための server か、どの tool がどの質問に答えるか、数字の読み方
など）。`config.ai.instructions` に文字列を入れると、既定の mount の server がそれを
持ちます。

```python
def hook_config(config):
    config.ai.enable = True
    config.ai.instructions = "Answer from what the tools return. Times are JST."
    return config
```

- 既定の `None` では、案内を渡さない（今までと同じ）。空文字や文字列でない値は、起動時に
  `Invalid config.ai: ...` で失敗する（`fast-domain-mcp` も同じ検査をする）。
- `initialize` の結果と、2026-07-28 の `server/discover` の結果の `instructions` に入る。
  HTTP mount と stdio のどちらでも同じ。
- client がそれをどこまで使うかは client 次第。tool を正しく呼ぶのに欠かせないことは、
  tool の description と `input_schema` に書く。
- session のたびに渡るので短く保つ。接続先・secret・実データの値は書かない
  （tool の結果と同じく、client の運営者に渡る）。
- server を組み立てるときに読むので、変えたらアプリを起動し直す。
- `config.ai.mounts` の mount は、自分の server を自分で組み立てる。この設定は及ばない。

### 結果の text の書き方

dict の結果は、`structuredContent` と、同じ内容の JSON text の両方で返ります（MCP は、
構造化した結果を返す tool が text も返すことを勧めている）。text の書き方は
`config.ai.tool_result_text` で選びます。

| 値 | text | 向き |
|---|---|---|
| `"indented"`（既定） | `json.dumps(result, indent=2)`。非 ASCII は `\uXXXX` | 1.x SDK と同じ text を期待する client |
| `"compact"` | `json.dumps(result, ensure_ascii=False, separators=(",", ":"))` | 結果が大きい、または日本語などを多く含む tool |

- どちらの text も、JSON として読めば `structuredContent` と同じ。変わるのは大きさだけ。
  日本語の 1 文字は、`"indented"` では 6 文字（`\uXXXX`）になる。行の多い結果では、
  `"compact"` で text が半分以下になる。
- 既定の mount の全 tool に及ぶ（tool ごとには選べない）。tool error の text と画像は
  変わらない。`"indented"` と `"compact"` 以外の値は、起動時に失敗する。
- 呼び出しのたびに読むので、テストでは `config.ai.tool_result_text` を差し替えるだけでよい。

### 画像を返す

tool は、構造化した結果の隣に画像を返せます。handler は `dict` の代わりに
`fast_domain.ai.registry.ToolResult` を返します。`structured` が今までの `dict`、
`images` が `ToolImage` の並びです。

```python
from fast_domain.ai.registry import ToolImage, ToolResult, mcp_tool

@mcp_tool(
    name="mine_py_get_item_photo",
    description="Return the photo of a mine-py item.",
    input_schema={
        "type": "object",
        "properties": {"item_id": {"type": "integer"}},
        "required": ["item_id"],
        "additionalProperties": False,
    },
)
def get_item_photo(arguments: dict) -> ToolResult:
    photo = load_photo(arguments["item_id"])  # existing service: bytes of a JPEG
    return ToolResult(
        structured={"item_id": arguments["item_id"], "photos": 1},
        images=(ToolImage(data=photo, mime_type="image/jpeg", caption="1. front"),),
    )
```

- `ToolImage.data` は画像ファイルそのもの（`bytes`）。base64 にするのは server bridge。
- `ToolImage.mime_type` は `image/jpeg` / `image/png` / `image/gif` / `image/webp` のどれか。
- `ToolImage.caption` は任意の短い text で、その画像の直前に置かれる（複数の画像を
  見分けるため）。
- 結果は、`dict` の結果と同じ JSON の text と `structuredContent` のあとに、画像が
  並ぶ。`dict` を返す tool の結果は、何も変わらない。
- 1 つの結果の画像の合計は `config.ai.tool_image_max_bytes`（既定 1 MiB）まで。
  種類が違う・画像でない・大きすぎる結果は、画像を 1 枚も送らずに tool error になる
  （文言は [対応する protocol revision](#対応する-protocol-revision) の表）。
- 画像は小さくしてから返す。client によっては、大きい画像や多くの画像を 1 つの結果で
  受け取ると表示できない。1 回に 1〜2 枚、長辺 1000 px 程度の JPEG が目安。
- 画像は、それを見る agent にとって信頼できない入力になりうる（画像の中の文字）。
  第三者が用意した画像を返す tool は、description にその由来を書く。
- HTTP mount と stdio のどちらでも同じ結果になる。

### 画面を出す（MCP Apps）

tool の結果を、client の会話の中の画面（MCP Apps。ChatGPT の Apps SDK の UI）で見せられます。
tool の結果の画像（`ToolImage`）はモデルへの入力で、ChatGPT はそれを利用者の画面に描かない。
利用者に見せたい画像や表は、画面で出します。

```python
from fast_domain.ai.registry import MCP_APP_MIME_TYPE, ToolResult, mcp_resource, mcp_tool

VIEW = "ui://mine-py/item-photo-1.html"  # 中身を変えたら URI も変える

@mcp_resource(
    VIEW,
    name="item_photo_view",
    mime_type=MCP_APP_MIME_TYPE,
    meta={"ui": {"prefersBorder": False, "csp": {"connectDomains": [], "resourceDomains": []}}},
)
def item_photo_view() -> str:
    return PHOTO_VIEW_HTML  # ui/initialize と ui/notifications/tool-result を扱う HTML

@mcp_tool(
    name="mine_py_show_item_photo",
    description="Show the photo of a mine-py item.",
    input_schema={...},
    meta={"ui": {"resourceUri": VIEW}},
)
def show_item_photo(arguments: dict) -> ToolResult:
    photo = load_photo(arguments["item_id"])  # existing service
    return ToolResult(
        structured={"item_id": arguments["item_id"], "found": True},
        meta={"image": {"data": base64.b64encode(photo).decode(), "mimeType": "image/jpeg"}},
    )
```

- `@mcp_tool(meta=...)` は、`tools/list` のその tool の `_meta` になる。画面を指すのは
  `{"ui": {"resourceUri": "ui://..."}}`。`meta` のない tool の一覧は、今までと同じ。
- `@mcp_resource` は、`resources/list` と `resources/read` で返す資源を登録する。読む関数は
  引数を取らず、`str`（HTML など）か `bytes` を返す（sync でも async でもよい。軽い処理にする）。
  `meta` は、一覧と中身の両方の `_meta` に入る（画面の `ui` の設定。`csp` など）。
- `ToolResult.meta` は、結果の `_meta` になる（JSON 安全化をかける）。client が画面に渡す
  データで、モデルが読む text と `structuredContent` には入らない。2026-07-28 の経路では、
  SDK が自分の `io.modelcontextprotocol/serverInfo` を同じ `_meta` に足す。
- 資源の登録は、tool と同じく `config.ai.tool_packages` の import の副作用で行う。server を
  組み立てるとき（起動時）に資源が 1 つもなければ、`resources` の能力も、`resources/list`・
  `resources/read` も出さない（今までと同じ）。
- 知らない URI は `Unknown resource: <uri>`（JSON-RPC の `-32602`）。読む関数の失敗と、`str`・
  `bytes` でない戻り値は `Failed to read resource: <uri>`（`-32603`。例外はログにだけ出す）。
- 画面は client の中の隔離された枠で動く。外への通信を許すかは、`meta` の `ui.csp` で決める
  （`connectDomains` を空にすれば、画面は外と通信しない）。画像は `_meta` に入れて渡し、
  `data:` の URI で出せる。
- client は画面を URI ごとに覚えることがある。画面の HTML を変えたら、URI も変える（中身の
  ハッシュを URI に入れるなど）。
- `config.ai.mounts` の mount は、自分の server を自分で組み立てる。この登録は及ばない。

### まとまり（Toolset）と窓口の組み立て

`@mcp_tool` で登録した tool は、全部が既定の mount に出ます。どの mount にどの tool を出すかを
選びたいときや、同じ tool を mount ごとに別の接続先で出したいときは、tool を**まとまり**
（`Toolset`）に登録し、**窓口**（1 つの mount の server）の側で、出すまとまりを選びます。
まとまりに登録しただけでは、どこにも出ません。

| 使うもの | 向き |
|---|---|
| `@mcp_tool` / `@mcp_resource` | 窓口が既定の mount 1 つで、tool を全部そこに出す |
| `Toolset` と `build_entry` / `build_server` | 窓口が 2 つ以上ある。tool が接続（API の client など）を受け取る。例外の文を外に出したくない。型から schema を作りたい |

#### tool を書く

```python
# mine_py/shop/ai_tools.py
from typing import Any

from mcp.server.mcpserver import Context

from fast_domain.ai.registry import MCP_APP_MIME_TYPE, ToolAnnotations
from fast_domain.ai.toolset import Toolset

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


class ShopInputError(Exception):
    """入力の直し方を伝える例外。文が client に見えてよいことにだけ使う。"""


shop_tools = Toolset("shop", connection=ShopClient, shown_errors=(ShopInputError,))


# 型から schema を作る tool。公式の SDK の MCPServer.tool と同じ書き方
@shop_tools.tool(title="Search items", annotations=READ_ONLY)
async def search_items(ctx: Context, keyword: str, limit: int = 10) -> dict[str, Any]:
    """Search the items of the shop."""
    client: ShopClient = ctx.request_context.lifespan_context
    return await client.search(keyword, limit)


# schema を手で書く tool。@mcp_tool と同じ書き方
@shop_tools.tool(
    "shop_status",
    title="Shop status",
    description="Return the status of the shop.",
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    annotations=READ_ONLY,
)
def shop_status(arguments: dict) -> dict:
    return load_status()


# 資源と、資源の template。公式の SDK の MCPServer.resource と同じ書き方
@shop_tools.resource("ui://shop/items-{version}.html", mime_type=MCP_APP_MIME_TYPE)
def earlier_items_view(version: str) -> str:
    return ITEMS_VIEW_HTML
```

`@toolset.tool(name=None, *, title, description, input_schema, annotations, meta)` は、
`input_schema` があるかどうかで動きが決まります。どちらも元の関数をそのまま返します。SDK の
`MCPServer.tool` が受ける `icons` と `structured_output`、`MCPServer.resource` が受ける `icons`、
`annotations`、`security` は、受けません。

| | `input_schema` あり | `input_schema` なし |
|---|---|---|
| 引数 | 検証済みの dict 1 つ | 関数の signature のとおり。`Context` の引数も使える |
| 知らない引数 | `input_schema` のとおり（`additionalProperties: False` なら断る） | 断る（SDK の `MCPServer` は、黙って捨てる） |
| 戻り値 | dict か `ToolResult` | SDK の決まりのとおり（`dict[str, Any]` なら `structuredContent` にも入る。`CallToolResult` もよい） |
| `description` | 必須 | なければ docstring |
| 接続 | 受け取らない | `ctx.request_context.lifespan_context` |
| 結果の text と画像の上限 | 既定の mount と同じ（`tool_result_text`、`tool_image_max_bytes`） | SDK のまま |
| 想定外の例外 | `Error executing tool <name>`。中身は[記録](#記録に残るもの)にだけ出す | 同じ |
| 文を見せる例外 | `shown_errors` の型 | SDK の `ToolError`（SDK が前に `Error executing tool <name>: ` を付ける） |

型から schema を作る tool が知らない引数を断るのは、絞り込みの名前を書き間違えた呼び出しに、
絞り込んでいない結果を返さないためです。関数は動かず、`argument_errors` の文が返ります。足りない必須の
引数があれば、一緒に知らせます（書き間違えた名前の、正しい名前であることが多いため）。断るのは、関数の
引数の名前だけです。引数の型が pydantic の model なら、中の知らない項目は、その model に
`extra="forbid"` を付けて断ります。`tools/list` の schema には `additionalProperties: false` を足しません（schema に合わない呼び出しを、理由を示さずに
送る前に捨てる client があるため）。

まとまりの決まり（`Toolset(name, *, ...)`）:

- `connection`: tool が要る接続の型。`None` なら、接続は要らない。
- `shown_errors`: `input_schema` のある tool で、文を client に見せてよい例外の型の並び。それ以外の
  例外の文は、接続先や SQL を含みうるので外に出さない（`@mcp_tool` は、どの例外の文も返す）。
  子の型も含むので、この用途専用の型を書く。`ValueError` を書くと、その子である pydantic の
  `ValidationError` の文（入力の値を含む）も見える。
- `argument_errors`: 型から作った schema に引数が合わなかったときに、client に見せる文を作る
  関数。tool の名前と pydantic の `ValidationError` を受け取る。知らない引数は、`type` が
  `extra_forbidden` の誤りになる。`None` なら SDK の文。
- `require_marks`: 真なら、`title` と `annotations` のない tool の登録を `ValueError` で断る。

同じ名前の tool、同じ URI の資源、`input_schema` があって `description` のない tool の登録は、
`ValueError` になります。`input_schema` は `"type": "object"` を持つ dict、`meta` は dict で、違えば
`ValueError` か `TypeError` になります。登録したものは `toolset.tools`（名前で引ける）と
`toolset.resources`（URI で引ける）で見られます。server は、組み立てるときに登録されている
ものを使うので、登録は import のときに済ませてください。

#### 窓口を組み立てる

`Part` が、まとまり 1 つをその窓口でどう出すかを決めます。

```python
# mine_py/entries.py
from contextlib import asynccontextmanager

from fast_domain.ai.config import McpMount
from fast_domain.ai.entry import Part, build_entry, build_server


def connect_to(shop: str):
    @asynccontextmanager
    async def connect():
        async with ShopClient(shop) as client:
            yield client

    return connect


def create_shop_mount(mount: McpMount):
    """McpMount.app_factory: 店舗ごとの窓口。"""
    shop = mount.params["shop"]
    return build_entry(
        mount.name,
        [Part(shop_tools, connect=connect_to(shop))],
        instructions=f"Answer about the shop {shop}.",
    )


def create_default_server():
    """config.ai.server_factory: 既定の mount と stdio の窓口。"""
    return build_server(
        "mine-py",
        [Part(own_tools), Part(shop_tools, connect=connect_to("trial"), only=["search_items"])],
    )
```

- `build_server(name, parts, *, title=None, icons=None, instructions=None)` は low-level の
  MCP `Server` を返す。`build_entry(...)` は同じ引数で、`McpMount.app_factory` が返す
  `(asgi_app, lifespan)` を返す。載せ方は既定の mount と同じ（stateless、JSON 応答、Host の検査は
  しない）。
- `Part(toolset, connect=None, only=None, around=None)`
  - `connect`: 引数のない関数で、接続を渡す async context manager を返す。窓口が動いている間、
    1 つだけ開き、その窓口の呼び出しで共有する。
  - `only`: 出す tool の名前（この順に並ぶ）。書くと、資源はその tool が指す画面
    （`meta` の `ui.resourceUri`）だけになり、template はその URI に合うもの（前の版の画面）だけに
    なる。ほかの資源は、読むこともできない。tool が `ctx.read_resource` で読むのも失敗する。
  - `around`: 引数のない関数で、普通の context manager を返す。その `Part` の tool の呼び出しと
    資源の読み取りの間だけ保つ（ログに店舗の印を付けるなど）。event loop の上で動くので、待つ
    処理を書かない。例外を握りつぶさない（片付けは `finally` に書く）。型から schema を作る tool の
    `MCPError` と、資源の読み取りの失敗は、ここを通って client に返る。ほかの tool の例外は、この中で
    応答に変わるので、届かない。
- tool から見える接続は、自分の `Part` のものだけ。接続の要らないまとまりの tool には `None` に
  見える。同じまとまりを何個の窓口で使ってもよく、窓口どうしで状態を共有しない。
- 型から schema を作る tool か資源を出す窓口は、中に SDK の `MCPServer` を持つ。`MCPServer` は、
  root logger に handler のないプロセスで作られると、stderr に出す handler を付け、root logger の
  レベルを INFO にする（SDK の動き）。
- `title` は、client に見せる名前。窓口の `name` が同じでも、`title` が違えば、起動の誤りの文と
  記録で見分けられる（`MCP entry 'shop' ('Shop A'): ...`）。

次のときは、窓口とまとまりの名前を挙げた `RuntimeError` で、起動が止まります。

| 条件 | 起きるとき |
|---|---|
| `Part` が 1 つもない。`Part` が tool も資源も出さない（登録する module の import 忘れなど） | 組み立て |
| 接続の要るまとまりに `connect` がない。要らないまとまりに `connect` がある | 組み立て |
| `connect` か `around` が、関数でない（呼んだ結果の context manager を渡したなど） | 組み立て |
| `only` に、まとまりにない名前がある。`only` が名前の並びでない | 組み立て |
| `input_schema` のある tool が、`tools/list` の形にならない（1 つあると、一覧の全体が client に返らない） | 組み立て |
| 2 つの `Part` に、同じ名前の tool か、同じ URI の資源がある | 組み立て |
| SDK が tool や資源を受け付けない（引数の型から schema を作れないなど） | 組み立て |
| `connect` が、async context manager を返さない（`@asynccontextmanager` の付け忘れなど） | lifespan の開始 |
| `connect` が渡した値が、まとまりの `connection` の型でない | lifespan の開始 |

#### 記録に残るもの

まとまりの tool と資源の失敗は、logger `fast_domain.ai.entry` に、窓口と tool（資源は、登録した URI）の
名前つきで残ります。

| 起きたこと | 残るもの |
|---|---|
| 想定外の例外 | ERROR。例外の文と traceback。資源は、もとの例外のものだけで、SDK が包んだ文（client が読もうとした URI を含む）は書かない |
| 型から schema を作る tool の `ToolError`、資源の `ResourceError` | INFO。失敗したことだけ。文は残さない |
| 引数が、型から作った schema に合わない。知らない引数がある | INFO。引数の名前だけ（知らない引数の名前は、client が書いたもの。100 字、20 個まで）。値も、dict の引数のキーも残さない |
| 知らない tool、知らない URI | INFO。client が書いた名前（100 字まで） |
| `shown_errors` の例外、引数が `input_schema` に合わない | 残らない |

想定外の例外の文を残すのは、原因を追うためです（client には決まった文しか返りません）。DB の例外
などの文には、行の値が入ることがあります。値を記録に残したくない tool は、例外を自分で受けて、
値の入らない例外に替えてから投げます（`raise ShopError("query failed") from None`。`from None` が
ないと、元の例外の文も traceback に出ます）。tool の中の `ctx.read_resource` が想定外の例外で
落ちたときは、SDK の例外の文を通して、読もうとした URI も traceback に出ます。

#### 既定の mount に使う（`server_factory`）

```python
def hook_config(config):
    config.ai.enable = True
    config.ai.instructions = "Answer from what the tools return."
    config.ai.server_factory = "mine_py.entries:create_default_server"
    config.ai.expose_builtin_task_log_tools = False
    config.ai.expose_builtin_error_log_tools = False
    return config
```

- 既定の mount と stdio の両方が、この関数の返す server を使う。起動のたびに 1 回呼ぶ。
  `config.ai.tool_packages` の import は、その前に済んでいる。
- 関数は普通の関数（coroutine でない）で、`build_server(...)` の戻り値を返す。形の誤り、import の
  失敗、関数の例外、`Server` でない戻り値は、起動を `RuntimeError` で止める。
- `@mcp_tool` / `@mcp_resource` で登録したものが残っていると、起動を `RuntimeError` で止めて名前を
  挙げる（どこにも出ないため）。組み込みのログツールも同じで、この設定とは一緒に使えない。
  上の例のように、`expose_builtin_*` を `False` にする。
- `config.ai.instructions` は、組み立てた server に案内がなければ、その案内になる。両方にあって
  違うときは、片方を黙って捨てずに `RuntimeError` で止める。
- factory はコードの構造なので、環境変数では変えられない（`McpMount.app_factory` と同じ）。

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
  期待する tool が登録されること。まとまりに登録した tool は `toolset.tools` で確かめる。
- Unit: handler 関数を直接呼び、入力 dict から既存 service / repository へ正しく委譲すること。
- Integration: `CONFIG_HOOK` 適用後に `config.ai.get_tool_packages()` が期待する package を返すこと。
- MCP smoke: in-memory MCP client/server か実 MCP client で `list_tools` と主要 tool call が通ること。

## 依存関係

MCP サーバライブラリは公式の `mcp` Python SDK を採用し、オプションの extra
`ai` の下に `mcp>=2.3.0,<3` でピン留めしています（AI を使わないインストールを
軽量に保つため）。`server.py` が直接 import する `jsonschema>=4.20.0` も、SDK の
推移依存に頼らず同じ extra に明示しています。
HTTP mount でも `fast-domain-mcp` でも、この extra のインストールが前提です。

```bash
pip install fast-domain[ai]
```

下流リポジトリは、fast-domain の pin を `50c1c2ff`（fast-domain#594、`mcp` 2.x への
移行）以降へ進めるとき、`mcp` 2.x
（と `jsonschema`）も解決できる必要があります。`mcp` 1.x のままの環境では
`fast_domain.ai.server` を import できません。

### 対応する protocol revision

- **2026-07-28**: `initialize` もセッションもない、1 リクエストで完結する revision。
  `server/discover`、`tools/list`、`tools/call` に答える。資源が登録されていれば
  `resources/list`、`resources/read` にも答える。ChatGPT のような両対応の
  クライアントは、最初にこの revision で `server/discover` を投げ、`initialize` へ
  のフォールバックを要さずにセッションを始められる。
- **2024-11-05、2025-03-26、2025-06-18、2025-11-25**: これまでどおり `initialize`
  ハンドシェイク経由で、同じ server から配信する。クライアント側の設定は不要。
- 上記以外の `MCP-Protocol-Version` は `400`（`-32022`、対応 version の一覧つき）。
  2026-07-28 の経路では、SDK は version より先に `params._meta` の envelope と
  `Mcp-Method` / `Mcp-Name` ヘッダを検査するため、envelope のない要求は version
  不明ではなく `-32602` の `400` になる。

transport の設定は従来どおり `StreamableHTTPSessionManager(json_response=True,
stateless=True)` で、`security_settings` は未設定にしている（Host ヘッダ=DNS
rebinding の検査はオフのまま。公開ホスト名で `421` にならない）。2.x で増えた引数は
既定値のままで、要求 body の上限 **4 MiB**（超過は `413`）はその既定値に由来する。
`create_app()` が作る app では、それより先に `config.files.max_json_body_bytes`
（既定 **2 MiB**、超過は `413`）が効く。MCP の mount は route ごとの上限を宣言できない
ので、2 MiB を超える要求を受けるときはこの設定を上げる
（[Files Guide](../files/README.md#size-limits) 参照）。

`tools/call` の結果と error 文言は 1.x から変わらない。どの失敗も `isError` が真で
text が 1 つの tool error result として返り、2026-07-28 と `initialize` のどちらの
経路でも同一になる。

| 条件 | text |
|---|---|
| 未登録の tool | `Unknown tool: <name>` |
| `arguments` が `inputSchema` に合わない（省略時は `{}`） | `Input validation error: <jsonschema の message>` |
| ハンドラが例外を送出 | `str(exc)` |
| 結果が dict でない（JSON 安全化の後。`ToolResult` は `structured` を見る） | `Unexpected return type from tool: <型名>` |
| `ToolResult.images` が並びでない。または `ToolImage` でないもの、空の `data`、`bytes` でない `data`、文字列でない `mime_type` / `caption` がある | `Invalid image content from tool` |
| 画像の `mime_type` が対応する種類でない | `Unsupported image type from tool: <mime_type>` |
| 画像の合計が `config.ai.tool_image_max_bytes` を超える | `Image content too large from tool: <合計> bytes (limit <上限>)` |
| `ToolResult.meta` が dict でない（JSON 安全化の後） | `Unexpected meta from tool: <型名>` |

dict の結果は `structuredContent` と、`json.dumps(result, indent=2)` の text 1 つ
になる（`config.ai.tool_result_text = "compact"` のときは、空白なしで文字をそのまま
書いた text。[結果の text の書き方](#結果の-text-の書き方)）。tool のハンドラは、今までどおり検証済みの引数 dict を受け取る。
`ToolResult` の結果は、`structured` がその dict と同じ扱いになり、text のあとに画像が
続く（`caption` のある画像は、その text、画像の順）。`meta` は結果の `_meta` になる
（[画面を出す](#画面を出すmcp-apps)）。

fast-domain の checkout で開発・テストする場合は、素の `uv sync` や
`uv sync --extra ai` ではなく `uv sync --all-extras --dev` を使います
（[テスト](#テスト) 参照）。extra ごとのインストール手順は
[Installation Extras](../installation.md) を参照してください。

## テスト

- Unit: レジストリの冪等性、`@mcp_tool` が期待どおりの `ToolDefinition` を返すこと、
  組み込みのタスクログツールが `safe_task_log_view` の agent-safe な view を返すこと
  （`message` と `option_json` を含まない。返すキーの集合は `test_task_log_tools.py` が固定する）。
  transport 非依存のサーバコアは、サブプロセスを立てずに in-memory MCP ストリームで
  検証する。`tests/unit_tests/ai/`
- Integration: `config.ai.enable=True` で `mount_path` に mount されること、
  auth enforcement（未認証は 401、非 admin は 403、admin は 200）、
  `tool_packages` の import によって下流ツールがレジストリに現れること。
  `external_auth` の挙動（metadata route、challenge、外部 token の 200/401/403/503）は
  `test_external_auth_mount.py`。`mount_path` ちょうど（末尾スラッシュなし）が
  redirect なしで guard に届くことは `test_mount_exact_path.py`。2026-07-28 の経路
  （`server/discover`・`tools/list`・`tools/call`）と `initialize` の経路が同じ結果と
  error 文言を返すことは `test_modern_protocol.py`（admin token と外部 token の両方）。
  `tests/integration_tests/ai/`
- Unit: `tools/call` の各規則（未登録・省略 `arguments`・検証 error・ハンドラ例外・
  dict でない結果・sync ハンドラのワーカースレッド実行・画像つきの結果と 3 つの画像の
  error）は `test_server_tools.py`。画像つきの結果が両方の経路で同じことは
  `test_modern_protocol.py`、stdio と同じ server で返ることは `test_stdio.py`。
- `config.ai.instructions`、`config.ai.tool_result_text`、`config.ai.tool_image_max_bytes`:
  検査と既定、server が案内を持つこと、compact の text は
  `tests/unit_tests/ai/test_server_settings.py`。案内が両方の
  経路で届くことと compact の text が両方の経路で同じことは `test_modern_protocol.py`、
  不正な設定で何も登録せずに起動が失敗することは `test_ai_mount.py`、stdio は `test_stdio.py`。
- 画面（MCP Apps）: 資源の登録、一覧と中身、知らない URI と読む関数の失敗、tool と結果の
  `meta`、資源がないときに何も出さないことは `tests/unit_tests/ai/test_server_ui.py`。
  2 つの経路で同じことは `test_modern_protocol.py`、stdio は `test_stdio.py`。
- tool の印と表示名（`annotations` / `title`）: 値の検査と、登録に残ることは `test_registry.py`、
  `tools/list` に出る形と、書かない tool の一覧が変わらないことは `test_server_tools.py`。
  組み込みツールの印は `test_task_log_tools.py` と `test_error_log_tools.py`。2 つの経路で同じ
  ことは `test_modern_protocol.py`、stdio は `test_stdio.py`。
- まとまりと窓口: 登録の決まりは `tests/unit_tests/ai/test_toolset.py`、組み立て・接続の
  分離・例外の文・記録・`only`・`around`・資源は `test_entry.py`、SDK の `MCPServer` と同じ応答を
  返すことは `test_entry_parity.py`（2 つの経路の生の応答を比べる）、`config.ai.server_factory` は
  `test_server_factory.py`（stdio を含む）。2 つの mount に同じまとまりを出すことと、同じ app の
  2 回目の起動は `tests/integration_tests/ai/test_entry_mounts.py`（factory は
  `tests/fixtures/ai_server_factories.py`）。
- 外部 token の検証: 設定の検証と token の検証は `tests/unit_tests/ai/test_external_auth.py`、
  拒否理由の分類（ログ専用）は `test_external_auth_details.py`。拒否ログの行は
  `tests/integration_tests/ai/test_external_auth_logging.py`。
- 追加 mount（`config.ai.mounts`）: 設定の検証は
  `tests/unit_tests/ai/test_mount_validation.py`、factory の読み込み・principal は
  `tests/unit_tests/ai/test_mounts.py`。mount 間の壁、`accept_admin_tokens`、起動と停止（503）は
  `tests/integration_tests/ai/test_extra_mounts.py`（factory は
  `tests/fixtures/ai_mount_factories.py`）。
- ガードの拒否と停止中の mount の 503 の応答（status、header、body のバイト列）:
  `tests/unit_tests/ai/test_responses.py`。
- transport の 4xx ログ: helper 単体は `tests/unit_tests/ai/test_transport_log.py`、mount 経由は
  `tests/integration_tests/ai/test_transport_error_logging.py`。
- `ai.doctor`: 設定・IdP metadata・route の検査（HTTP は mock）は
  `tests/unit_tests/ai/test_doctor_*.py` を検査の部品ごとに分ける
  （`run`: 全体の実行・出力・既定の client、`configuration`、`idp`、`server`、
  `exposure_mocked`、`mounts`: `--mount`、`task`: invoke タスクと登録）。共通の test double と
  builder は `tests/fixtures/ai_doctor.py`（`mcp` を module レベルで import しない）。
  公開範囲の検査を実 app に当てるのは
  `tests/integration_tests/ai/test_doctor_exposure.py`。
- 環境変数（`FAST_DOMAIN_AI_*`）: `tests/unit_tests/test_config_hook_ai_env.py`。
- 下流の config hook の配線テストには `fast_domain.testing.mock_external_idp`
  を使う（[External IdP auth](#testing-external-auth) 参照）。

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
- [ChatGPT web with Auth0](./chatgpt_auth0.md)

## Authentication Requirement

The HTTP MCP mount accepts fast-domain access tokens of `admin` users only.
Enabling `config.ai.enable=True` requires working fast-domain authentication:
auth must be enabled, JWT key material must be configured, and Bearer or Cookie
transport must be enabled. Otherwise application assembly fails and `/mcp` is
not mounted. The MCP guard never forwards an anonymous request to the child ASGI
app. The mount rejects WebSocket upgrades; only the HTTP methods of the
Streamable HTTP transport are served.

Both `<mount path>` and `<mount path>/` (for example `/mcp` and `/mcp/`) are
served by the guard, for every HTTP method, with no redirect between them. A
Starlette mount matches `<mount path>/...` only, so the registration
(`mount_ai_app`, through `register_guard` in `api/mounts.py`) also adds a route
for the exact path next to the mount. Both share one guard instance, so
they use the same `external_auth` bundle. The exact-path route is not in the
OpenAPI schema, and a root mount (`mount_path = "/"`) adds no extra route. A
WebSocket upgrade to the exact path is refused by the router; one to
`<mount path>/` is closed by the guard with 1008.

`config.ai.external_auth` adds a second credential path for access tokens issued
by an external IdP; it does not replace the one above and does not relax the
requirement. See [External IdP auth](#external-idp-auth).

## External IdP auth

ChatGPT web (custom MCP server / plugin) cannot present a fast-domain access
token, a static bearer token, an API key or a custom header. The only credential
it attaches is an access token that it obtained itself through an OAuth 2.1
authorization-code flow with PKCE. Clients that send a static bearer token
(Codex over HTTP, scripts) keep working unchanged.

fast-domain does not become an OAuth authorization server. An external IdP
(Auth0 first) is the authorization server; fast-domain is an OAuth **protected
resource** only: it publishes RFC 9728 metadata and validates a JWT access token
against the IdP JWKS. Which IdP is used, its registration, and who is allowed is
deployment policy that the downstream application sets in its config hook (the
same split as Google sign-in). For the Auth0 setup walkthrough see
[ChatGPT web with Auth0](./chatgpt_auth0.md).

With `config.ai.external_auth` unset (the default) nothing changes: same routes,
same status codes, same response headers and bodies, no `WWW-Authenticate`.

### Flow

1. The client calls the MCP URL without a token and expects `401` with
   `WWW-Authenticate: Bearer resource_metadata="<url>"`.
2. It fetches the protected resource metadata and reads `resource` and
   `authorization_servers`.
3. It runs authorization code + PKCE against the authorization server and sends
   `resource=<the metadata resource value>` (RFC 8707). The IdP copies that value
   into the token `aud`.
4. It calls the MCP URL with `Authorization: Bearer <IdP access token>`.

### Configuration

```python
from fast_domain.ai.config import McpExternalAuthConfig

def hook_config(config):
    config.ai.enable = True
    config.ai.allow_in_production = True
    config.ai.external_auth = McpExternalAuthConfig(
        issuer="https://tenant.example.auth0.com/",
        jwks_url="https://tenant.example.auth0.com/.well-known/jwks.json",
        resource="https://api.example.com/mcp",
        allowed_subjects=["auth0|0123456789abcdef"],
    )
    return config
```

| Field | Meaning |
| --- | --- |
| `issuer` | Expected `iss` claim, compared as an exact string. No trailing-slash normalization (Auth0 issuers end with `/`). Also the single entry of `authorization_servers` in the metadata. |
| `jwks_url` | Where signing keys are fetched. Set explicitly (copy it from the IdP discovery document); fast-domain does not fetch the discovery document. |
| `resource` | Canonical public URL of the MCP endpoint, for example `https://api.example.com/mcp`. Published as `resource` in the metadata and required in the token `aud`. Exact string comparison. |
| `allowed_subjects` | Exact `sub` values that may use the mount. |
| `required_scopes` | Every listed scope must be granted by the token. Empty means no scope check. |
| `scopes_supported` | Published in the metadata. `None` publishes `required_scopes`. Lets a deployment advertise for example `offline_access` without a code change. |
| `algorithms` | Accepted JWS algorithms, RSA family only (`RS256`, `RS384`, `RS512`, `PS256`, `PS384`, `PS512`). Default `["RS256"]`. |
| `jwks_cache_seconds` | TTL of the cached key set. Default `3600`. |

### Environment variables

`fast_domain.config_hooks.ai.apply_ai_env_overrides(config)` reads the variables
below. The fast-domain dev hook (`fast_domain.config_hook:hook_config`) calls it,
so a checkout is configured from `.env` without a code edit. With none of them
set nothing changes: `config.ai.enable` stays `False` and `external_auth` stays
`None`. A downstream hook calls `apply_ai_external_auth_env_overrides(config)` to
reuse the same parser and variable names instead of parsing its own.

| Variable | Applied to | Format |
| --- | --- | --- |
| `FAST_DOMAIN_AI_ENABLED` | `config.ai.enable` | `1`/`true`/`yes`/`on`, `0`/`false`/`no`/`off`; any other value raises `ValueError` |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_ISSUER` | `external_auth.issuer` | string, used verbatim |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_JWKS_URL` | `external_auth.jwks_url` | string, used verbatim |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_RESOURCE` | `external_auth.resource` | string, used verbatim |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_ALLOWED_SUBJECTS` | `external_auth.allowed_subjects` | comma-separated; entries are stripped and empty entries dropped |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_REQUIRED_SCOPES` | `external_auth.required_scopes` | whitespace-separated |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_SCOPES_SUPPORTED` | `external_auth.scopes_supported` | whitespace-separated |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_ALGORITHMS` | `external_auth.algorithms` | comma-separated; entries are stripped and empty entries dropped |
| `FAST_DOMAIN_AI_EXTERNAL_AUTH_JWKS_CACHE_SECONDS` | `external_auth.jwks_cache_seconds` | integer; an invalid value raises `ValueError` naming the variable |

- Unset, empty and blank values mean "not set".
- ISSUER, JWKS_URL, RESOURCE and ALLOWED_SUBJECTS are the four required
  variables. When `config.ai.external_auth` is `None` and at least one of them is
  set, a bundle is started from `McpExternalAuthConfig()`; the optional variables
  alone never create one.
- Each variable that is set replaces that one field. A bundle that the hook set
  before keeps its other fields; the helper builds a new instance and does not
  mutate the hook's object.
- The helper does not validate. Startup validation (below) reports an incomplete
  or wrong bundle with every problem, so a partial set of variables fails startup
  instead of running without external auth.
- Scopes are whitespace-separated because a scope token may contain a comma. A
  subject that contains a comma cannot be given through the variable; set it in
  the hook.
- `config.ai.allow_in_production` has no variable on purpose: exposing the mount
  in production stays a decision written in the downstream hook.
- The variables above are for the default mount only. The extra mounts of
  `config.ai.mounts` have their own variables, see
  [Environment variables for mounts](#environment-variables-for-mounts).

### Startup validation

`setup_ai_feature` validates the bundle next to `validate_http_security()`, in
every environment, and raises `RuntimeError` listing every problem:

- `issuer` and `jwks_url` are absolute `https` URLs without a fragment.
- `resource` is an absolute `https` URL with a path (the root path is rejected)
  and without a query or fragment. `http` is accepted only for a loopback host
  when `exec_env` is not production.
- `issuer` differs from `config.auth.access_token_issuer`. The guard routes a
  bearer token by its unverified `iss`, so the two issuers must not collide.
- `allowed_subjects` is non-empty and every entry is a non-empty string without
  surrounding whitespace.
- `algorithms` is a non-empty subset of the RSA list above. `none` and HS* can
  never be configured.
- `required_scopes` and `scopes_supported` entries are non-empty strings without
  whitespace, quotes or backslashes (they are written into `WWW-Authenticate`).
- `jwks_cache_seconds` is a positive integer.

The path of `resource` is **not** compared with `config.ai.mount_path`. The
default mount may be published under another path than it is served at, when a
reverse proxy rewrites the path:

| | Public URL (what the client and the IdP see) | Path in the app |
| --- | --- | --- |
| MCP endpoint | `resource`, for example `https://api.example.com/public/mcp` | `config.ai.mount_path` (`/mcp`); the proxy rewrites `/public/mcp` to it |
| Metadata | `https://api.example.com/.well-known/oauth-protected-resource/public/mcp` | the same path; the proxy passes it unchanged |

The guard still accepts only tokens whose `aud` is `resource`, and its challenge
points at the public metadata URL. Without such a proxy the two paths must be
equal, and startup does not catch a mismatch (for example a typo in `resource`):
the app answers `404` at the public path, and `ai.doctor --base-url` reports a
failed `challenge` check. An extra mount is stricter: the path of its `resource`
must equal its `path`, see [Startup validation](#startup-validation-1) of the
extra mounts.

### Protected resource metadata

- Route: `/.well-known/oauth-protected-resource` followed by the path of
  `resource` (RFC 9728 section 3.1). For `https://api.example.com/mcp` that is
  `/.well-known/oauth-protected-resource/mcp`. The root path is not served.
- Registered by `setup_ai_feature` only when `external_auth` is set (idempotent).
  `GET`, unauthenticated, `200`, `application/json`,
  `Cache-Control: public, max-age=300`, not part of the OpenAPI schema.
- Body: `resource`, `authorization_servers` (`[issuer]`),
  `bearer_methods_supported` (`["header"]`) and `scopes_supported` (omitted when
  empty).
- The metadata URL in a challenge is the origin of `resource` plus the route path.
  A deployment whose reverse proxy rewrites paths must route that public URL to
  this route. There is no override setting.

### Guard behaviour and responses

WebSocket and non-HTTP scopes are handled as before, and `config.auth.enable`
false still returns `503` first. For an HTTP request the guard reads
`Authorization: Bearer <token>` independently of `config.auth.enable_bearer`
(that flag governs fast-domain tokens only). If `external_auth` is set and the
unverified `iss` of the bearer token equals `external_auth.issuer` exactly, the
external path decides and the token is never tried as a fast-domain token.
Otherwise the existing path (`resolve_stream_auth_user(required_role="admin")`)
runs unchanged. The unverified `iss` only selects the path; a bearer value that
is not a parseable JWT goes to the existing path, which rejects it with `401`.

Responses when `external_auth` is set:

| Case | Status | `WWW-Authenticate` |
| --- | --- | --- |
| No credential, or the existing path answers 401 | 401 | `Bearer resource_metadata="<metadata url>"`, plus `scope="<required scopes>"` when `required_scopes` is non-empty |
| External token invalid (malformed, alg, kid, signature, iss, aud, exp, nbf, missing sub) | 401 | `Bearer error="invalid_token", resource_metadata="<metadata url>"` |
| External token valid, subject not in `allowed_subjects` | 403 | none |
| External token valid and allowed, a required scope is missing | 403 | `Bearer error="insufficient_scope", scope="<required scopes>", resource_metadata="<metadata url>"` |
| JWKS cannot be fetched or parsed (or the fetch is suppressed by the failure cooldown) and no usable cached key exists for the `kid` | 503 | none |
| Existing path answers 403 (fast-domain user without admin) | 403, unchanged | none |

Bodies stay `{"detail": "..."}` with generic categories ("Invalid access token",
"Subject is not allowed", "Insufficient scope", "Token verification is
unavailable"). They never echo token content and never say which claim failed.

### What is verified

All of the following are required for an external token:

- Header `alg` is in `algorithms` and `kid` is a non-empty string; otherwise the
  token is rejected before any key lookup, so a disallowed algorithm (including
  `none` and an HS256 token signed with the public key) never triggers a JWKS
  fetch.
- The key is looked up by `kid` in the key set from `jwks_url`. An unknown `kid`
  after the permitted refresh is an invalid token.
- Signature, `exp`, `iss` (exact), `aud` and `sub` are required; `leeway` is 60
  seconds. `aud` may be a string or a list; only `resource` is accepted.
- `sub` is in `allowed_subjects` (exact match). This is distinct from an invalid
  token (`403`, not `401`).
- Granted scopes are the union of the space-separated `scope` claim and the `scp`
  claim (string or list of strings); every `required_scopes` entry must be
  present.

What is **not** verified or used: roles, permissions, email, `azp` and any other
claim. The principal is not mapped to a fast-domain user, no `auth_users` row is
read or written, and tools receive no caller information. External IdP tokens
are accepted by the MCP guard only: a REST route such as `GET /auth/me` rejects
them with `401`. (The registry tools stay that way. A server that an extra mount
builds itself reads the verified issuer and subject from the request, see
[The principal](#the-principal).)

The shared JWKS cache (`fast_domain/auth/jwks_cache.py`, also used by Google
sign-in) fetches through the `auth` egress profile ([Egress Guide](../egress.md))
and keeps only RSA keys with a `kid`. It is keyed by URL and behaves as follows:

- **TTL.** A key set is cached for `jwks_cache_seconds`; an expired one is
  refreshed before it is used.
- **Unknown `kid`.** At most one forced refresh per 60 seconds per URL, so random
  `kid` values cannot make the server fetch on every request.
- **Failure cooldown.** A failed fetch (transport error, HTTP error status,
  invalid JSON, a document that is not a JWKS, or no usable RSA key) starts a
  30 second cooldown for that URL. During it no fetch is made, for an expired key
  set or for a forced refresh: a request that would have needed the fetch is
  answered at once, with `503` unless the stale-on-error rule below applies.
  Requests answered from a key set that is still inside its TTL are not affected.
  During an IdP outage the server therefore makes one fetch per cooldown per URL,
  not one per request. A successful fetch clears the cooldown. The cooldown is per
  URL and is not configurable.
- **Stale on error.** When refreshing an expired key set fails or is suppressed by
  the cooldown, a `kid` that the expired key set contains is still accepted, as
  long as the key set was fetched less than
  `jwks_cache_seconds + min(jwks_cache_seconds, 300)` seconds ago. A `kid` that
  the key set does not contain gets `503` (not `401`), because the server cannot
  tell whether the key exists. Stale keys are only served after a failed or
  suppressed refresh, never in place of one.
- **Key revocation.** A key that the IdP removed from its key set stays trusted
  for up to `jwks_cache_seconds + min(jwks_cache_seconds, 300)` seconds while
  fetches keep failing; while fetches succeed the limit is still
  `jwks_cache_seconds`. A short `jwks_cache_seconds` keeps the bound short too
  (never more than twice the TTL).
- **Logging.** Each failed fetch logs one WARNING from
  `fast_domain.auth.jwks_cache` with the JWKS URL, the error, the type of its
  cause and whether a cached key set can still be served. Suppressed fetches and
  requests answered from the cache do not log. The record never contains the
  `kid`, token content or the response body.

### Rejection log lines

The HTTP responses above never change. The server log says why a bearer token
was rejected, so a first connection that fails is not just `invalid_token`. All
lines are INFO, not WARNING: errorlog captures WARNING on `fast_domain` loggers,
and anonymous requests to a public endpoint must not create error-log rows.

| Line | When |
| --- | --- |
| `MCP external token accepted: iss=... sub=...` | an external token was accepted |
| `MCP external token rejected: invalid_token (<detail>)` | `401`; `<detail>` is one of `malformed`, `algorithm`, `kid`, `unknown_kid`, `signature`, `expired`, `not_yet_valid`, `audience`, `missing_claim`, `subject`, `other` |
| `... invalid_token (audience): token aud=..., configured resource=...` | the `audience` detail, with both values; compare them first when ChatGPT is rejected |
| `MCP external token rejected: subject_not_allowed (sub=...)` | `403`; shows the `sub` the IdP really issued |
| `MCP external token rejected: insufficient_scope` / `jwks_unavailable` | `403` / `503` |
| `MCP bearer token rejected: it is not a JWT; ...` | the existing path answered `401` for a value that is not a parseable JWT. An opaque or encrypted access token usually means the IdP did not apply the API audience |
| `MCP bearer token rejected: it has another issuer than ...` | the existing path answered `401` for a JWT whose unverified `iss` is a string other than `external_auth.issuer`. Compare `issuer` with the IdP discovery document, including a trailing slash |

Rules:

- `aud` and `sub` are logged only from a token whose signature was verified.
  PyJWT checks the signature before the claims, and the verifier re-reads `aud`
  with the same checks and only the audience check off, so a forged token with an
  odd `aud` logs `signature` and no `aud`.
- A line for a rejected token writes the token's `aud` or `sub`, and the
  configured `resource` of the `audience` line, with `repr`, cut to 200
  characters; a newline in a value is escaped and cannot forge a log line.
- The line for an accepted token writes the configured `issuer` and the token's
  `sub` without `repr` or truncation. By then the token is fully verified and
  its `sub` has matched an entry of `allowed_subjects`, so both values are
  strings that the configuration of the mount contains.
- Never logged: the token, any claim of an unverified token (the unverified
  `iss` is not printed either), a raw claim set, and PyJWT exception text.
- The lines of an extra mount (`config.ai.mounts`) end with ` mount=<name>`, for
  example `MCP external token accepted: iss=... sub=... mount=takamine`. Of the
  two `MCP bearer token rejected` lines, only the "another issuer" line has
  another text on an extra mount: it names `external_auth.issuer of this mount`
  instead of `config.ai.external_auth.issuer`, and on a mount with
  `accept_admin_tokens=False` it says that the mount accepts external tokens
  only, in place of the statement that the value was tried as a fast-domain
  token. The "not a JWT" line has the same text on every mount. On a mount with
  `accept_admin_tokens=False` the existing path does not run, so the guard
  writes these two lines when it answers `401` itself. The lines of the default
  mount keep their text.

### Transport error log lines

The MCP transport (the `mcp` SDK) writes the reason of a `4xx` only into the
response body, and the access log shows only the status. For every `4xx` that the
transport sends to an authorized request (a fast-domain admin token or an
external token), the server log has one INFO line from
`fast_domain.ai.api.auth_guard`, written after the last body chunk:

```text
MCP transport answered <status> to <rpc>: <detail>; protocol_version=<v>, accept=<v>, content_type=<v>, session_id=<present|absent>
```

- `<rpc>` is the method name of the request body (`'tools/list'`), `'response'`
  for a JSON-RPC response, `'batch of <n>'`, `'unknown message'`, or
  `'unparsed body'` when the body is empty, is not JSON, or was never read (the
  transport refuses `406` and the content type before it reads the body).
  `'body over 65536 bytes'` means the transport read more than 65536 bytes; only
  that many are copied for the label, the app still reads every byte.
- `<detail>` is the `error.message` of the JSON-RPC error in the response, else
  the `detail` of a JSON object, else the first 200 bytes of the body. A
  validation error carries the values that failed; every `input_value=...` in it
  is replaced with `input_value=<redacted>`, so the cause stays readable
  (`input_type=str`) without the client's data. The 2.x SDK opens a validation
  message with a four-member union header, so the 200-character cap on the logged
  detail usually ends the line before the first `input_value`; the line then names
  the failing field (`JSONRPCRequest.params`) and the kind of error.
- `protocol_version`, `accept` and `content_type` are the request headers, or
  `None` when absent.

The responses never change, and nothing is logged for `2xx`, `3xx` or `5xx`, or
for the guard's own `401` / `403` / `503` (those never reach the transport; see
[Rejection log lines](#rejection-log-lines)). All values go through `repr` and are
cut to 200 characters. Never logged: request `params`, ids, the value of
`mcp-session-id` (only whether it was sent), tokens and cookies.

### One-mount bundle rule

Everything that authenticates one MCP mount is carried by one
`McpExternalAuthConfig` instance. The guard, the verifier and the metadata
endpoint receive it as an argument from `setup_ai_feature`; they never read
`config.ai.external_auth` themselves. The default mount uses the bundle in
`config.ai.external_auth`; every extra mount in `config.ai.mounts` carries its
own (see [Extra MCP mounts](#extra-mcp-mounts)).

### Extra MCP mounts

One process can serve several MCP entries, each with its own URL, token audience,
list of allowed people and server (instructions, resources, tool annotations, a
lifespan that owns a client). `config.ai.mounts` lists them next to the default
mount at `config.ai.mount_path`. fast-domain keeps what it is good at (the guard,
the token verification, the metadata route and the checks); the downstream
application builds the MCP server of each mount itself, through `app_factory`.

With `config.ai.mounts` empty (the default) nothing changes: same routes, status
codes, headers and log lines. There is no switch to turn the default mount off.

For the Auth0, forwarder and ChatGPT side of an extra mount see
[Connecting through an extra mount](./chatgpt_auth0.md#connecting-through-an-extra-mount).

```python
from fast_domain.ai.config import McpExternalAuthConfig, McpMount

def hook_config(config):
    config.ai.enable = True
    config.ai.allow_in_production = True
    config.ai.mounts = [
        McpMount(
            name="takamine",
            path="/stores/takamine/mcp",
            external_auth=McpExternalAuthConfig(
                issuer="https://tenant.example.auth0.com/",
                jwks_url="https://tenant.example.auth0.com/.well-known/jwks.json",
                resource="https://api.example.com/stores/takamine/mcp",
                allowed_subjects=["auth0|0123456789abcdef"],
            ),
            app_factory="domains.rakuten.mcp.server:create_mount",
            accept_admin_tokens=False,
            params={"store": "takamine"},
        ),
    ]
    return config
```

| `McpMount` field | Meaning |
| --- | --- |
| `name` | Required. Unique; appears in logs, checks and the principal. `default` is reserved for the default mount. |
| `path` | Required. Where the mount is served, for example `/stores/takamine/mcp`. Starts with `/`, is not `/`, has no whitespace, `?`, `#`, `{` or `}`. Compared without a trailing slash. |
| `app_factory` | Required. `"package.module:function"`, see the factory contract below. There is no `tool_packages` here: the tool registry is process-wide and stays with the default mount. |
| `external_auth` | The mount's own `McpExternalAuthConfig` bundle. `None` means only fast-domain admin tokens are accepted. |
| `accept_admin_tokens` | Default `True`. `False` accepts an external token for this mount's bundle and nothing else; it requires `external_auth`. |
| `params` | Free `dict[str, str]` for the factory (for example the shop URL). |

Like the default mount, each mount is registered twice: as a Starlette mount
(`<path>/...`) and as a route for the exact path (every HTTP method), both behind
the same guard, so `POST <path>` is answered without a redirect. When the mount
has `external_auth`, its metadata route is `/.well-known/oauth-protected-resource`
followed by the path of `resource` (RFC 9728 section 3.1), and its challenge
points at it.

#### Factory contract

`app_factory` is called exactly once per application startup, with the
`McpMount`, and returns a pair:

```python
def create_mount(mount: McpMount) -> tuple[ASGIApp, AsyncContextManager[Any]]: ...
```

- The first item is an ASGI callable `(scope, receive, send)`; the second is an
  async context manager that runs for the lifetime of the app (the session
  manager's task group, a client, ...).
- `ai_lifespan` calls the factories of all mounts before anything starts, so an
  import error, a call error or a wrong return shape fails startup with a
  `RuntimeError` that names the mount and leaves nothing running. It then enters
  the lifespan of the default mount (a fresh session manager, built by
  `server.create_default_mount`, the same pair a factory returns), then the
  context managers in the order of `config.ai.mounts`, and leaves them in reverse
  order on shutdown (`contextlib.AsyncExitStack`; the default mount last). The
  default mount is registered and started by the same functions as the extra
  mounts (`register_mount` and `start_mount` in `api/mounts.py`). A registered
  mount answers `503` while its context manager is not running: after it is left,
  and until it is entered again when the application starts a second time. The
  slot that forwards to the app is kept on `app.state`, so two applications in
  one process do not share it: stopping one leaves the other serving. Before the
  first startup the mount has no route at all (`404`), because `ai_lifespan` is
  what calls `setup_ai_feature`. If the application starts a second time, the
  factories run again (a session manager can be `run()` only once).
- The factory is a plain function, not a coroutine function. It runs at startup
  only; the setup of the application (`setup_ai_feature`) registers the guard
  without calling it.
- **The ASGI callable must not route by path.** The guard is registered twice
  per mount and the exact-path route does not move the mount prefix into
  `root_path`, so a Starlette sub-app would not match its own route. Do not
  return the result of `MCPServer.streamable_http_app()` as the callable either:
  it defaults to `host="127.0.0.1"`, which turns DNS rebinding protection on with
  loopback-only `allowed_hosts` (a request that carries the public host name gets
  `421`), and the lifespan of a mounted sub-app is not run by its parent.
- `app_factory` is trusted configuration, not input: it may be any importable
  module (it is not limited to `config.allowed_package_prefixes`).

`fast_domain.ai.entry.build_entry` returns this pair for a server built from
toolsets, with the transport settings of the default mount, so a factory can be
as short as `return build_entry(mount.name, [Part(shop_tools, connect=...)])`
(see [まとまりと窓口の組み立て](#まとまりtoolsetと窓口の組み立て)).

Recipe for a server built with `mcp.server.mcpserver.MCPServer`: use the session
manager's `handle_request` as the callable and its `run()` as the context
manager, with explicit transport security settings. This is the recipe that
`tests/integration_tests/ai/test_extra_mounts.py` runs
(`tests/fixtures/ai_mount_factories.py:create_mcpserver_mount`):

```python
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from fast_domain.ai import get_mcp_principal
from fast_domain.ai.config import McpMount


def create_mount(mount: McpMount):
    server = MCPServer(
        f"shop-{mount.params['store']}",
        instructions="What this shop's tools do",
        lifespan=shop_lifespan,  # optional: owns the shop's client
    )

    @server.tool()
    def save_page(ctx: Context) -> str:
        principal = get_mcp_principal(ctx.request_context.request.scope)
        ...

    # Builds ``server.session_manager``; the returned Starlette app is not used.
    server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )
    manager = server.session_manager
    return manager.handle_request, manager.run()
```

- `MCPServer.session_manager` exists only after `streamable_http_app()` was
  called, and `streamable_http_app()` is the call that fixes the transport
  settings.
- `enable_dns_rebinding_protection=False` matches the default mount (it runs
  without Host checks): the guard authenticates every request and the Host is
  the public name. To restrict it anyway, pass
  `allowed_hosts=[...]` and `allowed_origins=[...]` instead.
- `manager.run()` enters the server's `lifespan`, so the downstream lifespan runs
  with the app.

#### Guard

Each mount uses `AuthGuardASGIApp` with that mount's bundle. Two checks are the
wall between mounts: the token audience (`resource`) and the mount's own
`allowed_subjects`. With two mounts, a token whose `aud` is mount A's resource
gets `401` at mount B, and a token for mount B whose subject is listed only for A
gets `403` at B. The JWKS cache is keyed by URL, so mounts that use the same IdP
share one key set and the signature verifies at each of them.

The audience check stops a token from being replayed at another mount; it does
not decide who may enter. Whether the IdP issues a token for mount B to a person
who should use only mount A is IdP configuration, so do not rely on it: the list
of allowed subjects is what keeps a person out of a mount. A token whose `aud`
lists both resources is accepted at both mounts when its subject is in both
lists.

With `accept_admin_tokens=False` a request is authorized only by an external
token for this mount's bundle. Anything else (no credential, a fast-domain admin
token, a cookie) gets `401` `{"detail": "Authentication required"}` with this
mount's challenge, and is never passed to `resolve_stream_auth_user`. An external
token that fails verification gets the same responses as on the default mount.
With `accept_admin_tokens=True` (the default) the guard behaves as the default
mount does, including `403` for a fast-domain user without the admin role.

#### Startup validation

`setup_ai_feature` validates `config.ai.mounts` in every environment, after
`config.ai.external_auth` and before it mounts anything, and raises
`RuntimeError("Invalid config.ai.mounts: ...")` listing every problem. A message
that involves two mounts names both (a mount with a duplicate name also shows its
index in the list):

- `name` is a non-empty string, unique, and not `default`.
- `path` is valid (see the table) and no `path` equals, or is a path-segment
  prefix of, another mount's `path` or `config.ai.mount_path`, in both
  directions. `/stores/a/mcp2` is not under `/stores/a/mcp`; `/stores` is.
- `app_factory` has the shape `package.module:function` (importing it is left to
  startup).
- `params` maps strings to strings, `accept_admin_tokens` is a bool, and
  `accept_admin_tokens=False` has an `external_auth`.
- Every bundle passes `McpExternalAuthConfig.validate()` (problems are listed
  under the mount's name), and the path of its `resource` equals the mount `path`
  (a trailing slash does not matter). The default mount has no such check: it may
  be published under another path than `config.ai.mount_path`, see
  [Startup validation](#startup-validation) of the bundle.
- Across all bundles, including `config.ai.external_auth`, the `resource` values
  are pairwise different and so are the metadata route paths. Two resources on
  different hosts with the same path would otherwise register the same route.

#### The principal

After a request is authenticated, the guard stores a frozen
`fast_domain.ai.McpPrincipal` in `scope["state"]["mcp_principal"]` before it calls
the mounted app. It does so on the default mount too.

| Field | External token | Admin token |
| --- | --- | --- |
| `kind` | `"external"` | `"admin"` |
| `issuer` | the mount's `external_auth.issuer` | `config.auth.access_token_issuer` (may be `None`) |
| `subject` | the verified `sub` | the user id as a string |
| `mount` | `McpMount.name` | `McpMount.name` |

`mount` is `"default"` for the mount at `config.ai.mount_path`. No `auth_users`
row is read or written for an external principal.

The MCP SDK passes the HTTP request to a handler (`ServerRequestContext.request`,
`ctx.request_context.request` in an `MCPServer` tool and in a typed tool of a
`Toolset`), so a tool or a server reads the principal with
`get_mcp_principal(request.scope)` to write an audit record or to show tools per
person. The scope is used on purpose: whether a context
variable reaches the handler depends on which task the session manager runs it
in. The state dict is replaced for every request, so a principal never carries
over. Registry tool handlers keep their signature (`handler(arguments)`) and
receive no principal.

#### Log lines and checks

The guard's accepted, rejected and transport log lines of an extra mount end with
` mount=<name>` (see [Rejection log lines](#rejection-log-lines)); the lines of
the default mount keep their text. `check_ai_mcp` fails in production while
`config.ai.enable` is true, passes with `allow_in_production` for the default
mount and every extra mount, and lists each mount (name, path, whether
`external_auth` is configured, `accept_admin_tokens`) in its detail.

`uv run invoke ai.doctor --mount <name>` runs the read-only diagnostics against one
extra mount (see [Diagnosing the setup: `ai.doctor`](#diagnosing-the-setup-aidoctor)).

#### Environment variables for mounts

A downstream hook declares the mounts in code and the deployment supplies the
per-mount values (issuer, JWKS URL, resource, allowed subjects). Call
`fast_domain.config_hooks.ai.apply_ai_mount_env_overrides(config)` after the hook
has set `config.ai.mounts`:

```python
from fast_domain.ai.config import McpMount
from fast_domain.config_hooks.ai import (
    apply_ai_external_auth_env_overrides,
    apply_ai_mount_env_overrides,
)

def hook_config(config):
    config.ai.enable = True
    config.ai.mounts = [
        McpMount(
            name="shop-a",
            path="/stores/shop-a/mcp",
            app_factory="domains.rakuten.mcp.server:create_mount",
            accept_admin_tokens=False,
            params={"store": "shop-a"},
        ),
    ]
    apply_ai_external_auth_env_overrides(config)  # the default mount
    apply_ai_mount_env_overrides(config)  # every mount of config.ai.mounts
    return config
```

With the deployment supplying:

```env
FAST_DOMAIN_AI_MOUNT_SHOP_A_EXTERNAL_AUTH_ISSUER=https://tenant.example.auth0.com/
FAST_DOMAIN_AI_MOUNT_SHOP_A_EXTERNAL_AUTH_JWKS_URL=https://tenant.example.auth0.com/.well-known/jwks.json
FAST_DOMAIN_AI_MOUNT_SHOP_A_EXTERNAL_AUTH_RESOURCE=https://api.example.com/stores/shop-a/mcp
FAST_DOMAIN_AI_MOUNT_SHOP_A_EXTERNAL_AUTH_ALLOWED_SUBJECTS=auth0|0123456789abcdef
```

- **Who calls it.** Only a hook that declares `config.ai.mounts` calls the helper.
  `apply_ai_env_overrides` and the fast-domain dev hook
  (`fast_domain.config_hook:hook_config`) never read `FAST_DOMAIN_AI_MOUNT_*`: the
  dev hook runs in the fast-domain checkout, where no mount is declared, and a
  variable that another project exported must not fail `import fast_domain.config`.
  A deployment whose hook does not call the helper ignores these variables
  silently, as it does the default-mount variables today.
- **Names.** `FAST_DOMAIN_AI_MOUNT_<TOKEN>_EXTERNAL_AUTH_<FIELD>`. `<FIELD>` is one
  of the eight suffixes of the [default-mount table](#environment-variables)
  (`ISSUER`, `JWKS_URL`, `RESOURCE`, `ALLOWED_SUBJECTS`, `REQUIRED_SCOPES`,
  `SCOPES_SUPPORTED`, `ALGORITHMS`, `JWKS_CACHE_SECONDS`) with the same formats and
  parsers. An invalid integer raises `ValueError` naming the full variable.
- **Token.** The mount name in upper case with every character outside `A-Z` and
  `0-9` replaced by `_`: `shop-a` is `SHOP_A`, `Shop.B` is `SHOP_B`.
- **The environment never creates a mount.** A variable with the prefix
  `FAST_DOMAIN_AI_MOUNT_` that does not match a declared mount and one of the
  eight fields (a typo, a token of a mount that is not declared, a variable for
  `allow_in_production` or `accept_admin_tokens`) raises `ValueError` naming the
  variable and listing the known tokens. A silent no-op would hide the typo and
  leave the mount with the values from code.
- **Names that cannot be told apart.** Two mounts that map to the same token, or a
  name that maps to an empty token, raise `ValueError` naming the mounts. This is
  checked only when at least one non-blank `FAST_DOMAIN_AI_MOUNT_` variable is set,
  so a configuration that does not use the variables is never rejected for its
  names.
- **Bundle rule.** As for the default mount: a mount with `external_auth=None`
  gets a bundle only when at least one of `ISSUER`, `JWKS_URL`, `RESOURCE` or
  `ALLOWED_SUBJECTS` is set; the optional variables alone never create one. Each
  variable replaces one field. The mount and the bundle the hook set are replaced
  by modified copies (and `config.ai.mounts` by a new list), never mutated.
- **What stays in code.** `allow_in_production`, `accept_admin_tokens`, `path`,
  `app_factory` and `params` have no variable.
- **Validation.** The helper validates nothing. `setup_ai_feature` reports an
  incomplete bundle at startup (see [Startup validation](#startup-validation-1)),
  so a partial set of variables fails startup. Unset, empty and blank values mean
  "not set".

### Production opt-in

`check_ai_mcp` fails in production whenever `config.ai.enable` is true. Serving
ChatGPT needs the mount in production, so set `config.ai.allow_in_production =
True` to opt in explicitly: the check then passes and its detail states the mount
path, whether `external_auth` is configured and, when `config.ai.mounts` is not
empty, each extra mount. The flag changes the report
only, not startup behaviour. See the [Security Check Guide](../security_check.md).

### Testing external auth

`fast_domain.testing.mock_external_idp(monkeypatch, *, issuer=..., jwks_url=...,
audience=..., subject=...)` generates an RSA key pair, serves its JWKS to the
shared JWKS cache without network access, resets that cache for the test, and
returns a handle:

```python
from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.testing import mock_external_idp

def test_hook_wiring(monkeypatch):
    idp = mock_external_idp(monkeypatch, audience="https://api.example.com/mcp")
    config.ai.external_auth = McpExternalAuthConfig(
        issuer=idp.issuer,
        jwks_url=idp.jwks_url,
        resource=idp.audience,
        allowed_subjects=[idp.subject],
    )
    token = idp.mint(scope="mcp:read")
```

`idp.mint(**claims)` signs an RS256 token with default `iss`, `aud`, `sub`, `iat`
and `exp`; keyword arguments override a claim (`None` removes it), `headers=`
overrides the JWS header, `algorithm=` / `key=` change the signature.
`idp.add_key()` adds a rotated key, `idp.fetched_urls` records JWKS fetches, and
`idp.fetch_error` / `idp.jwks_payload` simulate an unavailable or malformed key
set. It is the counterpart of `mock_google_token_endpoint` (see the
[Auth Guide](../auth/README.md#google-authorization-code-sign-in)).

### Diagnosing the setup: `ai.doctor`

```bash
uv run invoke ai.doctor [--mount <name>] [--base-url https://<public host>] [--local-url http://127.0.0.1:<port>] [--no-color] [--strict]
```

A read-only diagnostic in the style of `auth.doctor`, registered through the `ai`
feature declaration, so it exists when `config.ai.enable` is true. It prints one
`[ok]` / `[warn]` / `[fail]` / `[hint]` line per check; `--strict` exits with
status 1 when any check fails. It is not exposed through the invoke API.

Without `--mount` (or with `--mount default`) it checks the default mount: the
bundle in `config.ai.external_auth`. `--mount <name>` checks one extra mount of
`config.ai.mounts` instead, one mount per run. Every check below that reads
`external_auth` then reads the bundle of that mount: the bundle validation, the
IdP discovery and key set, the metadata route, the anonymous challenge, the
`--base-url` origin and the exposure check. The MCP path is the `path` of the
mount, not `config.ai.mount_path`. An unknown name is one `[fail]` `mount` line
that lists the configured names (`default` and each `McpMount.name`); no other
check runs. The first line of a `--mount` run names the mount, so pasted output
says what it checked. The doctor makes no new kind of request for a mount: the
IdP requests, the `--base-url` probes and the exposure probes are the ones listed
below, with the mount's bundle and path.

The IdP requests go through the `auth` egress profile with a 10 second timeout
and no redirects. The `--base-url` probes use a plain client (not
profile-routed, like the `auth.doctor` JWKS probe) with a 5 second timeout and no
redirects. The discovery document is tried at
`<issuer>/.well-known/openid-configuration` first, then at the RFC 8414 URL
`https://<host>/.well-known/oauth-authorization-server<issuer path>`; the first
`200` JSON object wins. Values from a remote document are printed with `repr`
and cut; key material and tokens are never printed.

`--local-url` is the URL of the server itself for the `exposure` check (default
`http://127.0.0.1:<config.server_port>`). With `--base-url` the doctor makes
these requests, all anonymous (no `Authorization`, redirects not followed):

- the `metadata route` `GET` and the `challenge` `POST` (and its one slash
  redirect hop) through the base URL;
- the `exposure` probes: a `GET` of each probe path at the server itself
  (`--local-url`, a plain client with `trust_env=False`, so a loopback request
  never goes through an ambient proxy) and, for each probe whose local answer has
  a body, a `GET` of the same path through the base URL. One random nonce per run
  is part of the probe paths. Only paths and status codes are printed, never a
  response body or a header value.

| Check | Fails or warns when |
| --- | --- |
| `mount` | never fails, except for an unknown `--mount` name (FAIL, the only line of that run). HINT: with `--mount`, the first line, naming the mount and its path; without it, when `config.ai.mounts` is not empty, one line that names the extra mounts this run did not check and the `--mount NAME` option. Not printed without extra mounts |
| `mount config` | printed when `config.ai.mounts` is not empty, once per run (not for an unknown `--mount` name), for every mount whatever the `--mount` choice. FAIL: one line per problem of `mount_problems()` (`fast_domain.ai.api.mount_validation`), the function startup uses, so a configuration the server would refuse is reported before the restart. OK: `config.ai.mounts` is valid |
| `external_auth present` | FAIL: `config.ai.external_auth` is `None`. WARN (`--mount`): the extra mount has no `external_auth`, so it accepts fast-domain admin tokens only; the IdP and `--base-url` checks are skipped |
| `external_auth config` | FAIL: one line per problem of `McpExternalAuthConfig.validate()` (or the value is not a `McpExternalAuthConfig`) |
| `accept_admin_tokens` (`--mount`) | never fails; reports whether the chosen mount accepts fast-domain admin tokens next to external tokens (`McpMount.accept_admin_tokens`) |
| `production opt-in` | WARN: production `exec_env` without `allow_in_production` (one flag for the default mount and every extra mount) |
| `public paths` | never fails; printed for a valid bundle, with or without `--base-url`: the MCP path and the metadata path, which a forwarder in front of the server must pass and no other path needs to be public. The doctor builds this list itself (`DoctorRun.public_list` in `fast_domain.ai.ops.doctor.common`; `check_public_paths` in `configuration.py` adds the line). The paths of the checked mount come first, then those of every other mount (default mount included) whose `resource` has the same origin, because one forwarder in front of that origin serves them all |
| `idp discovery` | FAIL: neither discovery document loads |
| `idp issuer` | FAIL: the document `issuer` is not exactly the configured `issuer` (both are printed) |
| `idp jwks_uri` | WARN: the document `jwks_uri` differs from the configured `jwks_url` |
| `idp pkce` | FAIL: `code_challenge_methods_supported` lacks `S256` (ChatGPT refuses the server) |
| `idp endpoints` | FAIL: `authorization_endpoint` or `token_endpoint` is missing or not https |
| `idp iss parameter` | never fails; reports `authorization_response_iss_parameter_supported` and the ChatGPT redirect URI and CIMD client id that follow from it |
| `idp client registration` | never fails; reports CIMD, DCR (`registration_endpoint`) or "predefined client only" |
| `idp offline_access` | WARN: `scopes_supported` lacks `offline_access` (refresh may be unavailable) |
| `idp jwks` | FAIL: the key set at `jwks_url` does not load or has no RSA key with a `kid`; the count is reported |
| `base-url` (`--base-url`) | FAIL: `--base-url` is not an absolute http(s) URL with a host; none of the `--base-url` checks below runs and no probe is sent. Not printed for a usable URL |
| `metadata route` (`--base-url`) | FAIL: `GET <base-url><metadata path>` is not 200, or `resource` / `authorization_servers` differ from the config |
| `challenge` (`--base-url`) | FAIL: an anonymous `POST <base-url><MCP path>` (the path of `resource` for the default mount, the `path` of the mount for an extra one) is not 401 with a `WWW-Authenticate` that contains the expected `resource_metadata` URL. WARN: it needed one slash redirect to `<path>/` to get that `401` (the app does not redirect, so a forwarder or an older server version does) |
| `base-url origin` (`--base-url`) | WARN: the origin differs from the origin of `resource`, so the probe proves the app but not the public route |
| `local-url` (`--base-url`) | FAIL: `--local-url` is not an absolute http(s) URL with a host; no exposure request is sent |
| `exposure` (`--base-url`) | FAIL: an anonymous `GET` of a path that is not public (an unknown path, a sibling of the MCP path, `openapi_url`, `docs_url`, `redoc_url`) returns the status and bytes the server itself returns; every forwarded probe path is listed, and the text says to restrict the forwarder to exactly the paths of the `public paths` line. The sibling and near-miss probes are built from the path of the checked mount; no probe path is ever a public path of any mount. WARN: only a near miss (the MCP path plus a suffix, or a prefix before it) is forwarded, so the forwarder rule is not anchored; or the check could not run because the server is not reachable at the local URL (run the doctor on the server host or pass `--local-url`), or the server answered every probe with an empty body. HINT (not run): the origin of `--base-url` differs from the origin of `resource`, or `--base-url` is a loopback host or the local URL itself. OK: the count of probed paths that did not get the response of the server |

When `external_auth` is missing or invalid, the IdP and `--base-url` checks are
skipped with a single WARN. The statements about ChatGPT in the `idp iss
parameter` line come from the OpenAI documentation read on 2026-11-21, not from a
test; the output says so.

The app answers `POST /mcp` itself, with the guard's `401` and no redirect, so
that is the `[ok]` case of the `challenge` check. If the probe is redirected to
`/mcp/` anyway (a forwarder, or a server pinned before the exact-path route
existed), the check follows exactly that one hop, against the probed origin, and
reports `[warn]` instead of `[ok]`: a client that does not follow redirects would
fail. Any other redirect is a failure. A forwarder in front of the server must
pass the MCP path and the metadata path of each mount it serves.

For the default mount, the `challenge` probe and the `public paths` line use the
path of `resource`, not `config.ai.mount_path`: they describe the public side.
When the two paths differ, the probe gets its `401` only through a proxy that
rewrites the public path to `config.ai.mount_path`; asked directly, the app
answers `404` there and the check fails. That failure is how a wrong path in
`resource` shows up, because startup does not compare the two (see
[Startup validation](#startup-validation)).

The `exposure` check compares, for paths that are not public, what the base URL
answers with what the server itself answers. A probe counts as forwarded when
both the status code and the body bytes are equal; the error bodies of the
server are static, so an unknown path gets the same bytes locally and through a
forwarder that passes it, while a forwarder that blocks the path answers with its
own response. Paths under the mount (`<mcp>/...`) are not probed: the same guard
serves them. Running and configuring the forwarder stays on the deployment side;
the doctor only reports what answers.

Limits of the `exposure` check:

- It proves the probed paths only, for an anonymous client. A forwarder that puts
  its own login in front of other paths passes.
- A forwarder that rewrites paths is covered by the unknown-path probes only.
- A server whose error bodies differ per request is not detected by the
  unknown-path probes. A forwarder that answers a blocked path with exactly the
  bytes of the server is reported as forwarding.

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
