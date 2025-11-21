# Lifecycle Hooks Guide

## 概要

親プロジェクトから fast-domain のアプリケーションライフサイクル（起動/終了処理）をカスタマイズできます。

## 基本的な使い方

### 1. config で設定

```python
# mine-py/src/mine_py/__init__.py
from _.ConfigHook import get_config_from_hook

config = get_config_from_hook()

if type(config).__name__ == 'FastDomainConfig':
    config.lifecycle_hooks = [
        'src.db.lifespan:database_lifespan',
        'src.workers.arq_helper:redis_lifespan',
    ]
```

### 2. lifecycle 関数を実装

```python
# mine-py/src/db/lifespan.py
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
- 依存関係エラーを早期発見

### 形式

- `'module:function'` 形式で指定
- 不正な形式は `ValueError`

## ユースケース

### データベース + Redis

```python
config.lifecycle_hooks = [
    'src.db.lifespan:database_lifespan',  # 1番目
    'src.cache.lifespan:redis_lifespan',  # 2番目（DB依存）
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
- [Issue #006](../../issue/active/006_lifespan_configuration.md)
