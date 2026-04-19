# Issue #048: tasks.worker-start の Redis 自動起動対応

## ステータス
- **作成日**: 2026-03-29
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed

## 問題説明

`poetry run invoke tasks.worker-start` は、Redis が未起動の状態ではそのまま
`poetry run arq <worker_module>` を実行するため、worker 起動時に Redis 接続で失敗する。

一方で FastAPI 側は `config.arq.enable = True` のとき、app lifecycle で
`redis_bootstrap_lifespan -> arq_lifespan` を自動登録し、Redis 未起動時でも
`config.arq.redis_docker_auto_start = True` なら Docker 経由で起動を試みる。

そのため、同じ Arq/Redis 構成を使う worker 起動導線と API 起動導線で、
Redis bootstrap の有無が不一致になっている。

## 調査結果

### 1. API サーバ起動時の Redis 自動起動

- `src/fast_domain/__init__.py`
  - `config.arq.enable` が有効なとき
    `fast_domain.arq.bootstrap.redis_bootstrap_lifespan`
    と `fast_domain.arq.lifespan.arq_lifespan` を自動登録する
- `src/fast_domain/arq/bootstrap.py`
  - `ensure_redis_running()` が
    `config.arq.redis_docker_auto_start` を見て Redis Docker 起動を試みる
  - 実処理は `repom.redis.manage.RedisManager` と `generate()` を使う
  - readiness wait には `config.arq.redis_docker_start_timeout` を使う

### 2. worker 起動時の現状

- `src/fast_domain/arq/tasks/tasks.py`
  - `worker_start()` は env を組み立てた後、
    `c.run(f"poetry run arq {module_path}", pty=False, env=env)` を直接実行する
  - Redis bootstrap helper は呼ばれていない
- 現状テスト `tests/unit_tests/tasks/test_arq_tasks.py`
  - worker module と env 上書きだけを検証している
  - Redis 未起動時に bootstrap が走ることは未検証

### 3. guide と実装のズレ

- `docs/guides/arq/README.md`
  - worker 起動の正準導線は `tasks.worker-start*`
- `docs/guides/arq/arq_integration.md`
  - FastAPI 起動時は Redis bootstrap が動くと明記
  - worker 起動側には同等の bootstrap が書かれていない

現状の user expectation としては、
「API 起動時に Redis を自動起動できるなら worker 起動時も同様に動くべき」
という解釈が自然であり、運用導線の一貫性が不足している。

## 期待される動作

- `poetry run invoke tasks.worker-start` 実行時、
  `config.arq.redis_docker_auto_start = True` かつ Redis 未起動であれば、
  API 起動時と同様の Redis bootstrap を先に実行する
- すでに Redis が起動済みなら追加副作用なく worker 起動へ進む
- `config.arq.redis_docker_auto_start = False` の場合は現状どおり自動起動しない
- timeout や Docker 未導入時の失敗は、現行 bootstrap helper と同じ方針で例外化する

## 実装方針

### 採用方針: `worker_start()` から `ensure_redis_running()` を直接再利用する

最小差分で API 側と同じ bootstrap 実装を共有できるため、この案を採用する。

想定変更:

1. `src/fast_domain/arq/tasks/tasks.py`
   - `worker_start()` の `c.run(...)` 前に
     `fast_domain.arq.bootstrap.ensure_redis_running()` を呼ぶ
2. `tests/unit_tests/tasks/test_arq_tasks.py`
   - bootstrap helper が呼ばれることを patch で検証
   - `redis_docker_auto_start = False` 時に bootstrap を呼ばないことを検証
   - 既存の command/env 検証は維持
3. 必要なら guide 追記
   - `tasks.worker-start*` でも Redis auto-start が働くことを明記

### 不採用案: worker 用の専用 bootstrap wrapper を追加する

`worker_start()` 内に条件分岐を増やしたくない場合は、
worker 導線専用の薄い helper を追加してそこから `ensure_redis_running()` を呼ぶ。

ただし現時点では API と worker で分岐ロジックを分ける必要性は薄く、
第一案より優先度は低い。

## 実装計画

- [x] `worker_start()` の起動直前に Redis bootstrap を差し込む
- [x] `redis_docker_auto_start` の on/off に応じた unit test を追加する
- [x] bootstrap 失敗時に worker 実行へ進まないことを確認する
- [x] guide と issue 関連資料に worker 側 auto-start を追記する

## 完了基準

- `poetry run invoke tasks.worker-start` が Redis 未起動でも
  `config.arq.redis_docker_auto_start = True` なら起動できる
- `tasks.worker-start-no-cron` でも同様の Redis bootstrap 方針が適用される
- 既存の worker module / cron env 上書き挙動が壊れない
- bootstrap の unit test と worker task の unit test が追加・更新される
- guide の運用説明が実装と一致する

## 確認したい論点

1. `tasks.worker-start-no-cron` にも同じ Redis auto-start を適用するか
   - 現状の設計だと `worker_start()` 経由なので自動的に揃う見込み
2. worker 起動時のログ文言を API 側 bootstrap とどこまで揃えるか
3. 将来的に `poetry run arq ...` 直打ち導線まで面倒を見るか
   - 今回のスコープは invoke 経由の正準導線に限定するのが妥当

## 関連ドキュメント

- [Arq Guide](../../guides/arq/README.md)
- [Arq Integration](../../guides/arq/arq_integration.md)
- [Redis Docker](../../guides/arq/redis_docker.md)
- [Invoke Guide](../../guides/invoke/README.md)

## 関連 Issue

- [#028: Invoke と Arq の統合（現行実装ベース）](./028_invoke_arq_integration.md)
- [#029: create_invoke_task による Invoke-Arq ブリッジ](./029_create_invoke_task_for_arq_bridge.md)
- [#046: ArqConfig の未使用設定と runtime 表示の整理](../completed/046_arq_config_dead_fields_and_runtime_cleanup.md)
