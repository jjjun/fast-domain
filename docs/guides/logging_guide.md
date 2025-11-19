# Logging Guide for fast-domain

**最終更新:** 2025-11-19

## 🎯 fast-domain のロギング戦略

fast-domain は**ハイブリッド型パッケージ**です：

| 側面 | 使われ方 | 実行方法 |
|-----|---------|---------|
| **CLI ツール** | fast-domain 単体で実行 | `poetry run server` |
| **ライブラリ** | 他プロジェクトから利用 | `from fast_domain.decorators import list_endpoint` |

このため、ロギング戦略も**ハイブリッドアプローチ**を採用しています。

---

## 📚 ロギングの優先順位

fast-domain のロギングは以下の優先順位で動作します：

### 1. アプリケーション側の設定（最優先）

親プロジェクト（例: mine-server）が `logging.basicConfig()` または `dictConfig()` を使って設定している場合、**その設定が最優先**されます。

```python
# mine-server/main.py
import logging

# アプリケーション側でログ設定
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('logs/mine-server.log'),
        logging.StreamHandler()
    ]
)

# fast-domain を使う
from fast_domain import create_app
app = create_app(config)

# fast-domain のログも mine-server の設定に従う
```

### 2. fast-domain のデフォルト設定

アプリケーション側が設定していない場合、**fast-domain のデフォルト設定**が自動的に適用されます。

```python
# config.log_file_path に出力
# 例: data/fast_domain/logs/main.log

# ログレベル: DEBUG（ファイル）, INFO（コンソール）
# フォーマット: '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
```

---

## 🔧 実装の仕組み

### get_logger() のハイブリッドアプローチ

```python
# src/fast_domain/logging.py

def get_logger(name: str) -> logging.Logger:
    """fast-domain 用のロガーを取得（ハイブリッドアプローチ）"""
    global _logger_initialized
    
    logger = logging.getLogger(f'fast_domain.{name}')
    
    if not _logger_initialized:
        _logger_initialized = True
        
        # fast-domain のルートロガーを取得
        package_root_logger = logging.getLogger('fast_domain')
        
        # ハンドラーがない場合のみ、デフォルト設定を追加
        if not package_root_logger.handlers:
            # config.log_file_path を使ってデフォルト設定
            # ...
    
    return logger
```

**重要なポイント:**
- `logging.getLogger('fast_domain').handlers` をチェック
- **ハンドラーがない** → デフォルト設定を適用
- **ハンドラーがある** → アプリの設定を尊重（何もしない）

---

## 📋 使用例

### パターン1: CLI ツールとして実行（fast-domain 単体）

```bash
# fast-domain のディレクトリで実行
cd ~/projects/fast-domain
poetry run server
```

**動作:**
- アプリケーション側の設定なし
- fast-domain のデフォルト設定が適用
- ログ出力先: `config.log_file_path`（例: `data/fast_domain/logs/main.log`）
- コンソールにも出力

**ログ例:**
```
2025-11-19 10:30:15 - fast_domain.routes - INFO - Discovering routers from 1 path(s): ['src.routes']
2025-11-19 10:30:15 - fast_domain.routes - INFO - ✓ Successfully imported 'src.routes.users' (3 router(s))
```

### パターン2: ライブラリとして利用（親プロジェクトから）

```python
# mine-server/main.py
import logging

# アプリケーション側でログ設定
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.FileHandler('logs/mine-server.log'),
        logging.StreamHandler()
    ]
)

# fast-domain を使う
from fast_domain import create_app
from my_config import config

app = create_app(config)
```

**動作:**
- アプリケーション側の設定が優先
- fast-domain のログも `logs/mine-server.log` に出力
- フォーマットは mine-server の設定に従う

**ログ例:**
```
2025-11-19 10:30:15 [INFO] fast_domain.routes: Discovering routers from 2 path(s): ['src.routes', 'plugins.routes']
2025-11-19 10:30:15 [INFO] fast_domain.routes: ✓ Successfully imported 'src.routes.products' (5 router(s))
2025-11-19 10:30:15 [INFO] mine_server.service: Product service initialized
```

### パターン3: config_hook でカスタマイズ

```python
# mine-server/config_hook.py
def hook_config(config):
    # ログファイルパスをカスタマイズ
    config.log_file_path = "logs/mine-server-api.log"
    
    # ルーティングパスを設定
    config.router_paths = ["src.routes", "plugins.routes"]
    
    return config
```

```bash
# 環境変数で config_hook を指定
export CONFIG_HOOK_PATH=config_hook:hook_config
poetry run server
```

**動作:**
- アプリケーション側の設定なし
- fast-domain のデフォルト設定が適用
- ログ出力先: `logs/mine-server-api.log`（config_hook で指定）

---

## 🛠️ fast-domain 内部でのログ使用

### 基本的な使い方

```python
# src/fast_domain/routes.py
from fast_domain.logging import get_logger

logger = get_logger(__name__)

def discover_routers(config):
    logger.info(f"Discovering routers from {len(paths)} path(s): {paths}")
    # ...
    logger.error(f"✗ Failed to import module '{module_name}': {e}", exc_info=True)
```

**重要:**
- ✅ `from fast_domain.logging import get_logger` を使う
- ✅ `logger = get_logger(__name__)` でロガーを取得
- ❌ `logging.getLogger(__name__)` は使わない（ハイブリッドロジックが動かない）
- ❌ `setup_logging()` は存在しない（削除済み）

### ログレベルの使い分け

```python
logger = get_logger(__name__)

# DEBUG: 詳細な情報（開発時のみ）
logger.debug(f"Processing package: {package_name}")

# INFO: 正常な処理の進行状況
logger.info(f"✓ Successfully imported '{module_name}' ({router_count} router(s))")

# WARNING: 問題ではないが注意が必要
logger.warning(f"No router paths configured in config.router_paths")

# ERROR: エラーが発生した（スタックトレース付き）
logger.error(f"✗ Failed to import module '{module_name}': {e}", exc_info=True)
```

---

## 🧪 テストでのログ使用

### テストコードでのログ設定

```python
# tests/unit_tests/test_example.py
import logging

def test_example():
    # テスト用のログ設定
    logging.basicConfig(level=logging.DEBUG)
    
    # fast-domain の機能を使う
    from fast_domain.routes import discover_routers
    routers = discover_routers(config)
    
    # fast-domain のログもテスト用設定に従う
```

### ログ出力を無効化

```python
def test_without_logging():
    # ログ出力を無効化
    logging.disable(logging.CRITICAL)
    
    # テスト実行
    # ...
    
    # 再度有効化
    logging.disable(logging.NOTSET)
```

---

## 🔍 トラブルシューティング

### Q: fast-domain のログが出力されない

**A:** 以下を確認してください：

1. **`config.log_file_path` が設定されているか？**
   ```python
   from fast_domain.config import config
   print(config.log_file_path)  # None でない？
   ```

2. **ログディレクトリの権限は正しいか？**
   ```bash
   ls -la data/fast_domain/logs/
   ```

3. **アプリケーション側でログレベルを CRITICAL にしていないか？**
   ```python
   # これがあると全てのログが無効化される
   logging.disable(logging.CRITICAL)
   ```

### Q: fast-domain のログフォーマットが変わらない

**A:** アプリケーション側で `logging.basicConfig()` を呼んでいませんか？

```python
# アプリ側の設定が優先される
import logging
logging.basicConfig(
    format='%(message)s'  # ← この設定が fast-domain にも適用される
)
```

fast-domain のデフォルト設定を使いたい場合、アプリ側で `logging.basicConfig()` を呼ばないでください。

### Q: ログが重複して出力される

**A:** `get_logger()` を複数回呼んでいませんか？

```python
# ❌ 毎回 get_logger() を呼ぶ
def some_function():
    logger = get_logger(__name__)  # ← 毎回呼ばない
    logger.info("...")

# ✅ モジュールレベルで一度だけ
logger = get_logger(__name__)

def some_function():
    logger.info("...")
```

---

## 📖 関連ドキュメント

- **[repom の logging guide](../../submod/repom/docs/technical/hybrid_package_logging_strategy.md)**: ハイブリッドアプローチの詳細
- **[Python Logging HOWTO](https://docs.python.org/3/howto/logging.html)**: Python 公式ドキュメント
- **[FastAPI Logging](https://fastapi.tiangolo.com/advanced/behind-a-proxy/)**: FastAPI とのログ統合

---

## 🎯 まとめ

### fast-domain のロギング戦略

| ポイント | 説明 |
|---------|------|
| **ハイブリッドアプローチ** | CLI ツール + ライブラリ の両方に対応 |
| **優先順位** | アプリ側の設定 > fast-domain のデフォルト |
| **自動判定** | ハンドラーの有無で判断 |
| **設定不要** | `poetry run server` だけで動作 |
| **柔軟性** | アプリ側で完全に制御可能 |

### 基本的な使い方

```python
# fast-domain 内部
from fast_domain.logging import get_logger
logger = get_logger(__name__)
logger.info("Message")

# アプリケーション側（オプション）
import logging
logging.basicConfig(...)  # 設定したい場合のみ
```

**これだけです！** 🎉

---

**最終更新:** 2025-11-19  
**関連 Issue:** #004 (Router discovery error handling)
