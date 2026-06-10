# AI (MCP) ガイド

`ai` feature は、FastAPI アプリ内にインプロセスの MCP サーバを mount し、
AI エージェント（Claude Code や下流の mine-py エージェントなど）が
タスク実行履歴をツール経由で調査できるようにする統合レイヤーです。

- デフォルトは無効（`config.ai.enable = False`）
- MCP streamable HTTP transport を ASGI サブアプリとして `config.ai.mount_path`
  （既定 `/mcp`）に mount
- 既存の repom セッション管理・config_hook 解決・auth を再利用（別プロセスを立てない）
- stdio transport は本 feature では実装しない（ローカル専用エージェント向けは別 issue）

## 設定 (`config.ai`)

```python
@dataclass
class AiConfig:
    enable: bool = False
    router_path: str = "fast_domain.ai.api"
    mount_path: str = "/mcp"
    tool_packages: list[str] = field(default_factory=list)
    expose_builtin_task_log_tools: bool = True
```

| フィールド | 意味 |
|---|---|
| `enable` | feature の有効/無効。`config.ai.enable == True` で mount される |
| `router_path` | Feature Declaration の動的 router 解決先（`fast_domain.ai.api`） |
| `mount_path` | MCP ASGI アプリの mount パス（既定 `/mcp`） |
| `tool_packages` | 下流リポジトリが追加するツールパッケージ（import 副作用で登録） |
| `expose_builtin_task_log_tools` | 組み込みのタスクログツールを登録するか |

`config.ai.enable = True` のとき、`config.get_router_paths()` に
`fast_domain.ai.api` が含まれ、アプリ起動時の lifecycle hook
（`ai_lifespan`）が次を行います。

1. `expose_builtin_task_log_tools` が真なら組み込みツールを登録
2. `tool_packages` の各パッケージを import して下流ツールを登録
3. auth でガードした MCP ASGI アプリを `mount_path` に mount
4. MCP セッションマネージャ（streamable HTTP のタスクグループ）を起動

## アーキテクチャ

```
fast_domain/ai/
├── config.py            # AiConfig
├── registry.py          # @mcp_tool デコレータ + モジュールレベルのレジストリ
├── server.py            # MCP server 構築 + streamable HTTP ASGI + session lifespan
├── api/
│   ├── __init__.py      # ツール登録 + mount + ai_lifespan のオーケストレーション
│   └── auth_guard.py    # mount に REST 同等の auth を適用する ASGI ガード
└── tools/
    └── task_logs.py     # 組み込みの読み取り専用タスクログツール
```

- **registry.py**: `ToolDefinition`（name / description / input_schema / handler）と
  `@mcp_tool(...)` を提供。登録は name をキーにした冪等更新（再 import で重複しない）。
  MCP ライブラリに依存しない。
- **server.py**: レジストリを low-level MCP `Server` にブリッジし、stateless な
  streamable HTTP（`json_response=True`）の ASGI アプリとして公開。sync ハンドラは
  ワーカースレッドへ退避し、ブロッキング DB 処理がイベントループを止めないようにする。
- **api/auth_guard.py**: FastAPI の `Depends` は ASGI `Mount` には効かないため、
  mount を ASGI ガードで保護。REST のタスク系エンドポイントと同じ `admin` ロールを要求し、
  同じ JWT strategy / user manager を再利用する。`config.auth.enable` が偽のときは
  アプリ全体と同様に enforcement しない。

## ツールは presentation adapter

MCP ツールは薄い presentation adapter です。リポジトリへ直接アクセスせず、
既存の invoke リポジトリ層（`TaskLogRepository` + `TaskLogFilterParams`）に委譲し、
既存の `TaskLog.to_dict()` シリアライズをそのまま返します。これにより
フィルタ・シリアライズのロジックを REST と MCP で重複させません。

### 組み込みの読み取り専用タスクログツール

- `list_task_logs`: REST のタスクログ一覧と同じフィルタ意味論
  （タスク名・status・error_only・完全一致除外・ワイルドカードパターン除外・ページング）。
- `get_task_log`: id 指定で 1 件取得。エラー調査用に `message` と
  `option_json["traceback"]` を含む。
- `summarize_task_log_failures`: 任意のタスク名フィルタと時間/件数ウィンドウで、
  `status` と `error_type` 別に件数を集計（ノイジーなタスク群のトリアージ用）。

ミューテーション系ツール（再実行など）と mine-py 固有ツールは本 feature の対象外です。

## 下流リポジトリ（mine-py）からのツール追加

mine-py は fast-domain を fork せずに、`config_hook` で `config.ai.tool_packages` を
設定するだけで独自ツールを追加できます。`assets.task_packages` の動的解決と同じ考え方です。

```python
# mine-py の config_hook
def hook_config(config):
    config.ai.enable = True
    config.ai.tool_packages = ["mine_py.ai_tools"]
    return config
```

```python
# mine_py/ai_tools/__init__.py（import 副作用で登録）
from fast_domain.ai.registry import mcp_tool

@mcp_tool(
    name="my_tool",
    description="...",
    input_schema={"type": "object", "properties": {...}},
)
def my_tool(arguments: dict) -> dict:
    ...
    return {...}
```

## 依存関係

MCP サーバライブラリは公式の `mcp` Python SDK を採用し、オプションの extra
`ai` の下にピン留めしています（AI を使わないインストールを軽量に保つため）。

```bash
uv sync --extra ai
```

## テスト

- Unit: レジストリの冪等性、`@mcp_tool` が期待どおりの `ToolDefinition` を返すこと、
  組み込みツールが REST と同じシリアライズ形を返すこと（`TaskLog.to_dict()` とのパリティ）。
  `tests/unit_tests/ai/`
- Integration: `config.ai.enable=True` で `mount_path` に mount されること、
  auth enforcement（未認証は 401、非 admin は 403、admin は 200）、
  `tool_packages` の import によって下流ツールがレジストリに現れること。
  `tests/integration_tests/ai/`

```bash
uv run pytest tests/unit_tests/ai tests/integration_tests/ai -v
```

## 関連

- [Feature Declaration Guide](../feature/feature_declaration_guide.md)
- [Tracked Task](../invoke/tracked_task.md)
- [Repository Pattern Guide](../repository_pattern_guide.md)
