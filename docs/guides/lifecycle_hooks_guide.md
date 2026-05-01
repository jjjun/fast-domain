# Lifecycle Hooks Guide

## 概要

親プロジェクトから fast-domain のアプリケーションライフサイクル（起動/終了処理）をカスタマイズできます。

## 基本的な使い方

### 1. config で設定

```python
# src/your_project/config_hook.py
def hook_config(config):
    if config.package_name == 'fast_domain':
        config.lifecycle_hooks = [
            'src.db.lifespan:database_lifespan',
            'src.cache.lifespan:cache_lifespan',
        ]
    return config
```

### 2. lifecycle 関数を実装

```python
# src/db/lifespan.py
from contextlib import asynccontextmanager
from fastapi import FastAPI

@asynccontextmanager
async def database_lifespan(app: FastAPI):
    # 起動時
    await init_db()
    yield
    # 終了時
    await close_db()
```

## 重要な仕様

### 実行順序

- **起動**: 配列の順序通り
- **終了**: 逆順（LIFO）

```python
config.lifecycle_hooks = ['db:init', 'cache:init']
# 起動: db → cache
# 終了: cache → db
```

### エラーハンドリング

- ロード失敗時は **ERROR ログ + 起動中断**
- `ImportError` / `AttributeError` / `ValueError` をそのまま送出

### 形式

- `'module:function'` 形式で指定
- 不正な形式は `ValueError`

## ユースケース

### データベース + Redis

```python
config.lifecycle_hooks = [
    'src.db.lifespan:database_lifespan',  # 1番目
    'src.cache.lifespan:cache_lifespan',  # 2番目（DB依存）
]
```

### 依存関係の保証

配列の順序で依存関係を制御:
1. DB接続
2. キャッシュ初期化（DB必要）
3. ワーカープール（DB必要）

終了時は自動的に逆順でクリーンアップ。

## トラブルシューティング

### ImportError

**原因**: モジュールが見つからない  
**対処**: モジュールパスを確認

### ValueError

**原因**: 形式が `'module:function'` でない  
**対処**: `:` で区切られているか確認

### 起動しない

**原因**: lifecycle 関数内でエラー  
**対処**: ERROR ログを確認

## 関連

- [FastAPI Lifespan Events](https://fastapi.tiangolo.com/advanced/events/)
- [Issue #005](../issues/completed/005_lifespan_configuration.md)

補足:
- `config.db.postgres_docker_auto_start = True` の場合、`fast_domain.db.bootstrap:postgres_bootstrap_lifespan` が自動登録されます。
- `config.arq.enable = True` の場合、`fast_domain.arq.bootstrap:redis_bootstrap_lifespan` と `fast_domain.arq.lifespan:arq_lifespan` がこの順で自動登録されます。
- repom が利用可能な場合、DB cleanup 用 lifecycle も自動登録されます。
