# Arq Guide

`fast-domain` における `arq` は、次の 3 つの観点で把握します。

1. Redis をどう起動・管理するか
2. Arq worker をどう起動するか
3. アプリケーションから Redis pool / job enqueue をどう使うか

この feature は `assets` の非同期検証や cron 実行に加え、invoke task の on-demand job、
`arq_random` によるランダム実行、YouTube ダウンロード job のキャンセルも扱います。
この README は入口だけを扱い、実装詳細や運用詳細は個別 guide に寄せます。

## 最初に読む資料

1. [Arq Integration](./arq_integration.md)
2. [Redis Docker](./redis_docker.md)
3. [Arq Registry / arq_defs Guide](./arq_registry_and_defs.md)

## どの資料で何を見るか

- [Arq Integration](./arq_integration.md)
  - worker 起動
  - production launcher (`fast-domain-arq-worker`) の stdout mirror 失敗時の挙動
    (mirror だけを止め、日次 log と worker の監視は継続する)
  - FastAPI lifespan
  - built-in job / cron
  - `@task(..., arq_cron=...)` の全体像

- [Redis Docker](./redis_docker.md)
  - Redis Docker の生成、起動、停止
  - `config.arq.redis_docker_auto_start`
  - `repom.redis.*` task の使い方

- [Arq Registry / arq_defs Guide](./arq_registry_and_defs.md)
  - `register_arq(registry)`
  - `config.arq.definition_packages`
  - consumer project での拡張方法
  - worker build と cron auto registration の解決モデル

## 現行の正準導線

```bash
uv run invoke repom.redis.generate
uv run invoke repom.redis.start
uv run invoke tasks.worker-start
uv run invoke tasks.worker-start-no-cron
```

worker module の正準値は `fast_domain.arq.worker.WorkerSettings` です。
既定では cron 有効で起動し、止めたい場合のみ `tasks.worker-start-no-cron` を使います。

## Redis Connection Policy

ARQ worker, pool, and stale-job reconciliation connections use
`repom_config.redis_connection_kwargs()`. In production (`EXEC_ENV=prod` or
`production`), a non-local Redis host is rejected unless
`REDIS_ALLOW_INSECURE_REMOTE=true` is set. repom does not configure Redis TLS,
so enable this opt-in only when a tunnel or private network protects the
transport; Redis AUTH still crosses that transport in plaintext. Local Redis
hosts and non-production environments do not require the opt-in.

## 関連資料

- [Guides Index](../README.md)
- [Invoke Guide](../invoke/README.md)
- [Assets Guide](../assets/README.md)
- [Testing Guide](../testing/README.md)
- [Config Hook Guide](../config_hook.md)
- [Arq Registry / arq_defs Guide](./arq_registry_and_defs.md)
