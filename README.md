# fast-domain

**Fast Domain** は、開発者が開発環境で試しているサービスのドメイン部分のみを簡単に、最速でサービスとして公開できるFastAPIベースのモジュラーフレームワークです。

ドメイン単位でルーティングを管理し、`.env`を読み込んでルーター構成やファイル保存先を柔軟に切り替えられます。
設定変更は `CONFIG_HOOK` で `config_hook.py` に集約する運用を推奨します。

## Config Hook

`CONFIG_HOOK` を使った設定の流れと、このリポジトリで実際に何が上書きされるかは次を参照してください。

- [fast-domain Config Hook Guide](docs/guides/config_hook.md)
- [repom Config Hook Guide](submod/repom/docs/guides/features/config_hook_guide.md)


## セットアップ

```bash
# 依存関係のインストール
poetry install

# サーバー起動
poetry run server
# または
poetry run python -m fast_domain.run

# 設定フックを指定して起動する場合
export CONFIG_HOOK="myproject.config_hook:hook_config"
poetry run server
```

## テスト

```bash
# 全テストを実行
poetry run pytest

# 詳細表示で実行
poetry run pytest -v

# 特定のテストファイルのみ実行
poetry run pytest tests/unit_tests/test_config.py

# カバレッジ付きで実行（オプション）
poetry run pytest --cov=fast_domain
```

テストファイルは`tests/`ディレクトリ配下に配置：
- `tests/unit_tests/` - ユニットテスト
- `tests/integration_tests/` - 統合テスト

テストや CRUD 実装を進める前に、まず以下を参照してください。

- `docs/guides/testing/README.md`
- `docs/guides/decorators/README.md`
- `submod/repom/docs/guides/repository/README.md`
- `submod/repom/docs/guides/testing/README.md`

fast-domain は repom の `BaseModel` / `BaseModelAuto`、`BaseRepository` / `AsyncBaseRepository`、`FilterParams`、`create_test_fixtures()` を前提に設計されています。

## 診断コマンド

設定や Redis 接続状態をまとめて確認できます。

```bash
poetry run fast-domain-info
```

invoke 経由でも実行できます。

```bash
poetry run invoke dev.fast-domain-info
```

## ルーティングの設定

`config.router_paths`にPythonパッケージ名を指定して、そのパッケージ配下の`.py`ファイルから`router`を自動的に読み込みます。

### 設定方法（推奨）

設定は `CONFIG_HOOK` で `config_hook.py` に集約する運用を推奨します。

```python
# config_hook.py
def hook_config(config):
    # 単一のパスを指定
    config.router_paths = "src.routes"

    # 複数のパスを指定
    # config.router_paths = ["src.routes", "myapp.api"]

    # または add_router_path で追加
    # config.add_router_path("src.routes")
    # config.add_router_path("myapp.api")
    return config
```

### ルーティングファイルの書き方

各ルーティングファイルは`router`変数を定義します：

```python
# src/routes/health.py
from fastapi import APIRouter

router = APIRouter(prefix="/health", tags=["Health"])

@router.get("/")
async def health_check():
    return {"status": "ok", "message": "System is running"}

@router.get("/redis")
async def check_redis():
    # Redis接続チェックなど
    return {"status": "ok", "message": "Redis connection is healthy"}
```

### 環境変数での設定

CONFIG_HOOK経由で設定を上書きできます：

```bash
# 環境変数で指定
export CONFIG_HOOK="myproject.config_hook:hook_config"
```

### 単体で利用する場合
- `poetry run server` で起動すると既定値 (ポート8110) で待ち受けます。
- 保存先ディレクトリを切り替える際は `config_hook` で `config.data_path` / `config.upload_path` を設定します。
- カスタムルーターを組み込みたい場合は環境変数で `router_factory` を設定できます。

## デフォルト時の動作
- `.env` や環境変数が設定されていない場合は、既定ルーター（`fast_domain.shared` 配下）だけが読み込まれます。
- ファイルアップロードは `data/uploads/` 以下に保存されます。環境に応じてディレクトリが切り替わります。
- `.env` の読み込みや設定値の解決に失敗した場合も、同じ既定値にフォールバックします。
- Uvicorn サーバーの待ち受けポートは `8110` が既定値です。

### 環境変数での設定

環境変数でCONFIG_HOOKを指定することで、設定をカスタマイズできます：

```python
# config_hook.py
def hook_config(config):
    config.router_paths = ["src.routes", "src.api"]
    config.server_port = 9000
    return config
```

```bash
export CONFIG_HOOK="myproject.config_hook:hook_config"
poetry run server
```

### 注意: コードからの動的変更

`config` をアプリケーション内で直接変更する方法は、
実行タイミングによっては反映されず、運用上の混乱を招くため非推奨です。
設定は `config_hook` に集約してください。

## Fast Domain を単体起動してテストする

1. 依存関係をインストールします：
   ```bash
   poetry install
   ```

2. 必要であれば `.env` で `CONFIG_HOOK` を指定し、設定は `config_hook.py` に集約します。

3. 開発サーバーを起動します：
   ```bash
   poetry run server
   ```

4. ブラウザで `http://127.0.0.1:8110/` にアクセスすると `{ "status": "ok" }` が返ってくれば成功です。

5. OpenAPI ドキュメントは `http://127.0.0.1:8110/docs` で確認できます。

mine_server を終了したい場合は `Ctrl+C` で停止します。環境変数を外すことで既定の挙動に戻せます。

## 開発者ガイド

- [Repository Pattern A/B と依存性ヘルパーの使い方](docs/guides/repository_pattern_guide.md) — `src/fast_domain/dependencies.py` が提供するリポジトリ生成・ページネーション依存性の解説と実装例をまとめています。
