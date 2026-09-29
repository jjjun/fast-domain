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

### hook の呼び出し契約

lifecycle hook は次のいずれかの形式を取る callable でなければなりません:

- `app` を1つの位置引数として受け取る（FastAPI の `lifespan=` と同じ形）
- 引数を取らない

呼び出し形式は呼び出し前に `inspect.signature` で一度だけ判定されるため、
hook が2回呼び出されることはありません。どちらの形式にも合致しない場合
（例: 2個以上の必須引数を要求する）は、hook 名とシグネチャを含む
`TypeError` が発生します。hook 自身の呼び出しが `TypeError` を送出した場合
はそのまま伝播し、再試行はされません。

hook の戻り値は async context manager（`__aenter__` / `__aexit__` を持つ
オブジェクト）でなければなりません。`repom.database:get_lifespan_manager`
のような lifespan factory を呼び出さずに `config.lifecycle_hooks` へ直接
登録すると、factory 自身の戻り値には `__aenter__` / `__aexit__` がないため、
その旨を明示した `TypeError` になります。factory は呼び出した戻り値を
hook として登録してください（`_auto_register_repom_lifecycle` の実装を参照）。

### 終了処理の保証（起動失敗・例外時を含む）

`combined_lifespan` は、`__aenter__` に成功した hook を必ず「通常終了」
として逆順（LIFO）で終了処理します。これは次のいずれのケースでも同じです:

- 通常のシャットダウン
- 途中の hook が起動（`__aenter__`）の途中で失敗した場合（それより前に
  起動済みの hook が対象）
- combined lifespan の `yield` に例外（`asyncio.CancelledError` を含む）が
  投げ込まれた場合（起動済みの全 hook が対象）

「通常終了」とは、各 hook の `__aexit__` が例外情報なしで
（`__aexit__(None, None, None)` として）呼び出されるという意味です。その
ため、`yield` の後ろに直接書いたクリーンアップコード（`try`/`finally` で
囲んでいないもの）も、これらのケースすべてで必ず実行されます:

```python
@asynccontextmanager
async def database_lifespan(app: FastAPI):
    await init_db()
    yield
    await close_db()  # try/finally で囲まなくても必ず実行される
```

終了処理がすべて終わった後、起動失敗または `yield` に投げ込まれた元の
例外はそのまま（変更されずに）再送出されます。

ある hook の `__aexit__` 自体が例外を送出した場合は、hook 名付きで ERROR
ログに記録されるだけで、残りの hook の終了処理は中断されません。起動失敗
や `yield` での例外があれば、そちらが優先して再送出されます（`__aexit__`
側のエラーはログにのみ残ります）。通常のシャットダウンで `__aexit__` の
エラーが発生した場合は、全 hook の終了処理が終わった後、最初に発生した
そのエラーが送出されます。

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

### TypeError（シグネチャ不一致 / factory の登録ミス）

**原因**: hook が `app` 1個または引数なし以外のシグネチャを要求している、
または lifespan factory（`get_lifespan_manager` など）を呼び出さずに
そのまま登録している  
**対処**: エラーメッセージに含まれる hook 名を確認し、シグネチャを契約
（`app` 1個 または引数なし）に合わせる。factory の場合は呼び出した戻り値を
登録する

### 起動しない

**原因**: lifecycle 関数内でエラー  
**対処**: ERROR ログを確認

## 関連

- [FastAPI Lifespan Events](https://fastapi.tiangolo.com/advanced/events/)

補足:
- `config.db.postgres_docker_auto_start = True` の場合、`fast_domain.db.bootstrap:postgres_bootstrap_lifespan` が自動登録されます。
- `config.arq.enable = True` の場合、`fast_domain.arq.bootstrap:redis_bootstrap_lifespan` と `fast_domain.arq.lifespan:arq_lifespan` がこの順で自動登録されます。
- repom が利用可能な場合、`repom.database:get_lifespan_manager` の呼び出し結果が DB cleanup 用 lifecycle として自動登録されます。
- `config.tasks.enable = True` の場合、`fast_domain.invoke.registry:task_registry_lifespan` が自動登録されます。
- `config.errorlog.enable = True` の場合、`fast_domain.errorlog.capture:errorlog_lifespan` が自動登録されます。
- `config.ai.enable = True` の場合、`fast_domain.ai.api:ai_lifespan` が自動登録されます。

自動登録される hook の起動順は次の通りです（有効なものだけが登録されます）:

1. repom の DB cleanup lifecycle
2. `postgres_bootstrap_lifespan`
3. `redis_bootstrap_lifespan`
4. `arq_lifespan`
5. `task_registry_lifespan`
6. `errorlog_lifespan`
7. `ai_lifespan`
8. `config.lifecycle_hooks` のユーザー定義 hook（配列の順序通り）

ユーザー定義 hook は自動登録された hook のあとに起動し、終了時は逆順（LIFO）のため
最初に終了処理されます。そのため、ユーザー hook の起動時には上記の自動登録 hook が
すでに起動済みで、終了処理中も利用できます。
