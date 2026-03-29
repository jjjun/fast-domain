# Arq Guide

`fast-domain` における `arq` は、次の 3 つの観点で把握します。

1. Redis をどう起動・管理するか
2. Arq worker をどう起動するか
3. アプリケーションから Redis pool / job enqueue をどう使うか

この feature は `assets` の非同期検証処理と cron 実行を中心に運用されています。  
まずは次の順で読んでください。

## 最初に読む資料

1. [Arq Integration](./arq_integration.md)
2. [Redis Docker](./redis_docker.md)
3. [Arq Registry / arq_defs Guide](./arq_registry_and_defs.md)

## 現行の正準導線

### Redis の起動

Redis の Docker 管理は `repom` task を使います。

```bash
poetry run invoke repom.redis.generate
poetry run invoke repom.redis.start
```

停止・削除:

```bash
poetry run invoke repom.redis.stop
poetry run invoke repom.redis.remove
```

### Arq worker の起動

worker 起動の正準導線は `tasks.worker-start*` です。

```bash
poetry run invoke tasks.worker-start
poetry run invoke tasks.worker-start-no-cron
```

実行本体は Arq CLI で、既定の worker module は
`fast_domain.arq.worker.WorkerSettings` です。

`config.arq.redis_docker_auto_start = True` の場合、
この invoke task は Arq CLI 実行前に Redis bootstrap を試みます。
Redis が未起動でも、API 起動時と同じ helper を使って Docker 起動を行います。

consumer project でも worker module の正準値は同じです。
通常 Arq job は `config.arq.definition_packages` で worker に参加させ、
`@task(..., arq_cron=...)` を付けた invoke task は既定で
`config.tasks.task_packages` に連動して cron 登録されます。

### アプリケーション側の利用

FastAPI 側では `config.arq.enable = True` のとき、Redis bootstrap と
Arq pool lifespan が自動登録されます。  
コードからは `fast_domain.arq.get_redis_pool()` を使って job enqueue します。

## 関連資料

- [Guides Index](../README.md)
- [Invoke Guide](../invoke/README.md)
- [Assets Guide](../assets/README.md)
- [Config Hook Guide](../config_hook.md)
- [Arq Registry / arq_defs Guide](./arq_registry_and_defs.md)
