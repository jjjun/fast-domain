# Arq Integration

`fast-domain` の `arq` integration は、単なる Redis pool 利用だけではなく、
次の運用を前提にしています。

- FastAPI 起動時の Redis bootstrap
- FastAPI lifespan での Arq Redis pool 初期化
- `assets` worker による job 実行
- cron による定期再検証
- invoke task 経由の worker 起動

実装事実は主に次を参照します。

- `src/fast_domain/arq/`
- `src/fast_domain/arq/tasks/tasks.py`
- `src/fast_domain/arq/worker.py`
- `src/fast_domain/assets/tasks/arq_defs.py`
- `src/fast_domain/config_hook.py`

## 現行の運用像

### 1. 設定

`config_hook.py` で `arq` を有効化します。

```python
def hook_config(config):
    if config.package_name == "fast_domain":
        config.arq.enable = True
        config.arq.redis_port = 6381
        config.arq.worker_module = "fast_domain.arq.worker.WorkerSettings"
        config.arq.cron_enabled = False
    return config
```

補足:

- `worker_module` は worker 起動時に使う `WorkerSettings` の import path
- 正準では builder entrypoint を指す
- `cron_enabled` は worker 側の `cron_jobs` を有効化するフラグ
- worker 起動 task は `FAST_DOMAIN_ARQ_*` 環境変数で一時的に上書きできる

### 2. Redis の起動

Redis の Docker 管理は `repom.redis.*` を使います。

```bash
poetry run invoke repom.redis.generate
poetry run invoke repom.redis.start
```

詳細は [Redis Docker](./redis_docker.md) を参照してください。

### 3. worker の起動

Arq worker の正準導線は次です。

```bash
poetry run invoke tasks.worker-start
poetry run invoke tasks.worker-start-no-cron
```

意味:

- `tasks.worker-start`
  - 既定の `worker_module` を使う
  - `FAST_DOMAIN_ARQ_CRON_ENABLED=1` を設定して起動する
  - `config.arq.redis_docker_auto_start = True` なら起動前に Redis bootstrap を試みる
- `tasks.worker-start-no-cron`
  - 同じ worker を cron 無効で起動する
  - Redis bootstrap 方針は `tasks.worker-start` と同じ

実行本体はどちらも次の形式です。

```bash
poetry run arq <worker_module>
```

CLI 直打ちの例:

```bash
poetry run arq fast_domain.arq.worker.WorkerSettings
```

### 4. worker 実装

既定 worker は `fast_domain.arq.worker.WorkerSettings` です。

この entrypoint は `config.get_arq_definition_packages()` で解決した
`*.arq_defs` module を読み込み、registry / builder 経由で
最終 `WorkerSettings` を組み立てます。

現状の責務:

- `verify_asset_job`
  - asset 作成直後の個別検証
- `verify_failed_assets_job`
  - 失敗済みレコードの再試行
- `verify_stale_assets_job`
  - stale レコードの再検証

`cron_enabled=True` の場合のみ `cron_jobs` を組み込みます。

## FastAPI 側の挙動

### lifecycle

`config.arq.enable = True` のとき、app lifecycle に次が登録されます。

1. Redis bootstrap lifespan
2. Arq pool lifespan

このため、`poetry run server` でも `uvicorn fast_domain:app` でも、
アプリ lifecycle を通る起動であれば Arq 側の初期化が動きます。

### Redis pool の利用

アプリケーションコードからは `get_redis_pool()` を使います。

```python
from fast_domain.arq import get_redis_pool


async def enqueue_job():
    redis = await get_redis_pool()
    job = await redis.enqueue_job("verify_asset_job", asset_id=1)
    return {"job_id": job.job_id}
```

## 設定項目

`ArqConfig` の主要項目:

| 項目 | 型 | 役割 |
|---|---|---|
| `enable` | `bool` | Arq integration の有効化 |
| `redis_host` | `str` | Redis host |
| `redis_port` | `int` | Redis port |
| `redis_database` | `int` | Redis database |
| `redis_docker_auto_start` | `bool` | API 起動時に Redis Docker 起動を試みるか |
| `redis_docker_start_timeout` | `int` | Redis 起動待機用の設定値 |
| `worker_module` | `str` | worker 起動時に使う `WorkerSettings` path |
| `cron_enabled` | `bool` | worker の `cron_jobs` を有効化するか |

注意:

- この表には、現行コードで実際に参照されている設定項目だけを載せています
- `worker_module` と `cron_enabled` は worker 起動導線で使用されます
- `redis_docker_start_timeout` は Redis bootstrap 時の readiness wait に使用されます

## 環境別の使い分け

### local / CI

- Redis は必要時だけ `repom.redis.start`
- worker は `tasks.worker-start-no-cron` を基本にする
- cron を見たいときだけ `tasks.worker-start` を使う

### production

- Redis は常駐管理
- worker はプロセスマネージャ配下で常駐
- cron は `tasks.worker-start` 相当で有効化する

## テスト観点

現状の主なテスト:

- `tests/unit_tests/assets/test_arq_worker.py`
- `tests/unit_tests/tasks/test_arq_tasks.py`
- `tests/integration_tests/assets/test_arq_worker_cron_settings.py`
- `tests/unit_tests/arq/test_dependencies.py`
- `tests/unit_tests/arq/test_bootstrap.py`
- `tests/unit_tests/arq/test_lifespan.py`

docs を読むときは、`worker` 系と `pool/lifespan` 系の責務が分かれている前提で読むと追いやすいです。

## 関連 Issue

- [#028: Invoke と Arq の統合（現行実装ベース）](../../issue/active/028_invoke_arq_integration.md)
- [#029: create_invoke_task による Invoke-Arq ブリッジ](../../issue/active/029_create_invoke_task_for_arq_bridge.md)
- [#039: Invoke 一覧で Arq worker タスクが二重表示される](../../issue/completed/039_invoke_arq_task_duplicate_discovery.md)

## 関連資料

- [Redis Docker](./redis_docker.md)
- [Arq Registry / arq_defs Guide](./arq_registry_and_defs.md)
- [Invoke Guide](../invoke/README.md)
- [Assets Guide](../assets/README.md)
- [Arq Documentation](https://arq-docs.helpmanual.io/)
