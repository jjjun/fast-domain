# Issue #110: PostgreSQL / pgAdmin のサーバ起動時 Docker 自動起動

## ステータス
- **作成日**: 2026-05-01
- **完了日**: 2026-05-01
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed

## 背景

fast-domain では Redis について、`config.arq.redis_docker_auto_start = True` の場合に
API サーバ起動時の app lifecycle で Docker コンテナを自動起動する仕組みがある。

一方で、repom 側の DB が PostgreSQL の場合、PostgreSQL コンテナと pgAdmin コンテナは
`repom.postgres.start` で起動できるが、fast-domain のサーバ起動 lifecycle にはまだ
組み込まれていない。

そのため、`db_type = "postgres"` の開発環境で `poetry run server` または
`uvicorn fast_domain:app` を実行しても、PostgreSQL / pgAdmin は自動起動しない。

## 調査結果

### 1. Redis は lifecycle bootstrap として自動登録されている

- `src/fast_domain/__init__.py`
  - `config.arq.enable` が有効な場合、
    `fast_domain.arq.bootstrap.redis_bootstrap_lifespan`
    の後に `fast_domain.arq.lifespan.arq_lifespan` を登録している
- `src/fast_domain/arq/bootstrap.py`
  - `ensure_redis_running()` が `config.arq.redis_docker_auto_start` を見て
    Docker 起動を試みる
  - `repom.redis.manage.RedisManager` と `generate()` を利用している
  - readiness timeout は `config.arq.redis_docker_start_timeout` を使う

### 2. PostgreSQL / pgAdmin の Docker 管理は repom 側に既にある

- `submod/repom/repom/postgres/manage.py`
  - `generate()` が PostgreSQL 用 compose、初期化 SQL、pgAdmin `servers.json` を生成する
  - `start()` が `generate()` の後に `PostgresManager.start()` を呼ぶ
  - `config.pgadmin.container.enabled = True` の場合、compose に pgAdmin service も含まれる
- 現在の fast-domain 設定では:
  - PostgreSQL container: `fast_domain_postgres`
  - PostgreSQL port: `5434`
  - pgAdmin container: `fast_domain_pgadmin`
  - pgAdmin port: `5052`
  - DB name base: `fast_domain`
  - dev DB: `fast_domain_dev`

### 3. PostgreSQL の自動起動 hook はまだ存在しない

- `src/fast_domain/__init__.py` の lifecycle 自動登録は Redis / Arq / task registry が中心
- repom database lifecycle は DB connection cleanup が目的であり、Docker 起動はしない
- `src/fast_domain/run.py` も uvicorn 起動に専念しており、PostgreSQL 起動前処理はない

### 4. pgAdmin は PostgreSQL と同じ compose に含まれるが、状態判定に注意が必要

`PostgresManager.is_running()` は PostgreSQL コンテナ名だけを確認する。
そのため、PostgreSQL が起動済みで pgAdmin だけ停止している場合、
Redis と同じ「manager が running なら start しない」実装にすると
pgAdmin が起動されない。

pgAdmin も起動対象に含めるには、次のどちらかが必要。

1. `config.pgadmin.container.enabled` の場合は pgAdmin コンテナの状態も確認する
2. PostgreSQL が起動済みでも、pgAdmin が停止していれば compose `up -d` を再実行する

### 5. readiness は PostgreSQL 中心

`PostgresManager.start()` の readiness は `pg_isready` による PostgreSQL 確認であり、
pgAdmin UI の HTTP readiness までは待たない。

今回の要件が「pgAdmin コンテナも立ち上げる」なら compose 起動で十分だが、
「pgAdmin 画面へアクセス可能になるまで待つ」なら追加の readiness check が必要。

### 6. DockerManager は失敗時に `SystemExit` しうる

repom の `DockerManager.start()` は docker / docker-compose 失敗時に
`sys.exit(1)` する経路を持つ。fast-domain の bootstrap から使う場合は、
Redis bootstrap と同様に `SystemExit` / `TimeoutError` を `RuntimeError` に包み、
サーバ起動失敗理由を明確にする必要がある。

## 期待される動作

- `config.db_type == "postgres"` かつ PostgreSQL Docker 自動起動が有効な場合、
  API サーバ起動時に PostgreSQL コンテナを起動する
- `config.pgadmin.container.enabled == True` の場合、pgAdmin コンテナも起動する
- PostgreSQL / pgAdmin が既に起動済みの場合、不要な再起動や volume 削除はしない
- 自動起動が無効な場合は現状どおり Docker 起動を試みない
- Docker / docker-compose 不在、port 衝突、readiness timeout は明確な例外として報告する
- `poetry run server` と `uvicorn fast_domain:app` のどちらでも同じ bootstrap 方針が適用される

## 採用方針

Redis と同じく、PostgreSQL Docker 起動を **FastAPI lifecycle 上の bootstrap lifespan**
として実装する。

### 方針

1. PostgreSQL / pgAdmin 用の bootstrap module を追加する
   - 例: `src/fast_domain/db/bootstrap.py`
   - `ensure_postgres_running()` と `postgres_bootstrap_lifespan` を提供する

2. `load_lifecycle_hooks()` に自動登録する
   - repom DB cleanup lifecycle の後、task registry より前に登録する
   - DB を使う task registry warmup より前に PostgreSQL が利用可能になる順序を意識する

3. 起動条件は opt-in にする
   - `repom_config.db_type == "postgres"` を必須条件にする
   - さらに明示設定で有効化する
   - 本番や外部 PostgreSQL 利用時の意図しない Docker 起動を避ける

4. pgAdmin の状態も確認する
   - `config.pgadmin.container.enabled` の場合、
     PostgreSQL だけでなく pgAdmin container の running 状態も見る
   - PostgreSQL が起動済みでも pgAdmin が停止していれば compose `up -d` を実行する

5. 起動実処理は repom の既存管理機構を再利用する
   - `repom.postgres.manage.generate`
   - `repom.postgres.manage.PostgresManager`
   - 既存 compose 生成、初期化 SQL、pgAdmin `servers.json` 生成を二重実装しない

## 非採用方針

### `run.py` に起動前処理を追加する

`poetry run server` には効くが、`uvicorn fast_domain:app` や app import 経路では効かない。
Issue #034 で整理した Redis bootstrap 方針ともずれるため採用しない。

### PostgreSQL 起動を repom database lifecycle に混ぜる

repom database lifecycle は DB engine/session の lifecycle 管理が主責務であり、
Docker infra 起動を混ぜると責務が曖昧になるため採用しない。

### PostgreSQL が起動済みなら pgAdmin を無視する

今回の要件は pgAdmin も立ち上げることを含む。
PostgreSQL の状態だけで skip すると、pgAdmin 単独停止時に要件を満たせない。

## 実装計画

### Phase 1: 設定方針の追加

- PostgreSQL Docker auto-start の opt-in 設定を追加する
- 設定名と所属先を guide に沿って決める
  - fast-domain 側 runtime policy として持つか
  - repom 側の postgres container 設定に寄せるかを実装前に確認する
- fast-domain の標準 config hook では開発用途として有効化するかを明文化する

### Phase 2: bootstrap helper の追加

- `ensure_postgres_running()` を追加する
- `repom.config.config.db_type != "postgres"` では何もしない
- auto-start 無効時は何もしない
- `PostgresManager.is_running()` で PostgreSQL 状態を確認する
- pgAdmin enabled 時は `DockerCommandExecutor.is_container_running()` などで
  pgAdmin 状態も確認する
- どちらかが停止していれば `generate()` 後に `PostgresManager.start()` 相当を実行する
- `SystemExit` / `TimeoutError` を `RuntimeError` に包む

### Phase 3: lifecycle への統合

- `postgres_bootstrap_lifespan` を追加する
- `load_lifecycle_hooks()` で自動登録する
- 起動順序をテストで固定する
  - repom DB cleanup lifecycle
  - PostgreSQL bootstrap
  - Redis bootstrap
  - Arq lifecycle
  - task registry lifecycle

### Phase 4: テスト

- Unit test を追加する
  - `db_type != "postgres"` では何もしない
  - auto-start disabled では何もしない
  - PostgreSQL / pgAdmin 両方 running なら start しない
  - PostgreSQL stopped なら generate/start する
  - PostgreSQL running かつ pgAdmin stopped なら generate/start する
  - pgAdmin disabled なら pgAdmin 状態確認を要求しない
  - timeout / SystemExit を RuntimeError に変換する
- lifecycle 自動登録順序を検証する

### Phase 5: docs 更新

- PostgreSQL / pgAdmin Docker auto-start guide を追加または既存 guide に追記する
- `docs/guides/README.md` から参照できるようにする
- `fast-domain-info` で確認する運用手順も必要に応じて追記する

## テスト観点

- Unit test は Docker 実体を起動せず mock で検証する
- Docker 実体を使う runtime check は手動または integration として分離する
- 実 Docker 確認を行う場合は以下を確認する
  - `fast_domain_postgres` が起動する
  - `fast_domain_pgadmin` が起動する
  - `http://localhost:5052` に pgAdmin が公開される
  - `repom.info` または `fast-domain-info` で PostgreSQL 接続状態を確認できる

## 完了基準

- `db_type == "postgres"` かつ auto-start 有効時に、API サーバ起動で PostgreSQL が起動する
- pgAdmin enabled 時に、API サーバ起動で pgAdmin も起動する
- PostgreSQL 起動済み / pgAdmin 停止中の状態でも pgAdmin が起動対象になる
- auto-start disabled 時は Docker 起動を試みない
- Docker 起動失敗時の例外が明確で、サーバ起動失敗理由を追える
- unit test で主要分岐が検証されている
- 関連 guide / issue が更新されている

## 実装結果

### 完了した内容

1. fast-domain 側の DB runtime policy を追加した
   - `src/fast_domain/db/config.py`
   - `FastDomainConfig.db`
   - `config.db.postgres_docker_auto_start`
   - `config.db.postgres_docker_start_timeout`

2. PostgreSQL / pgAdmin bootstrap を追加した
   - `src/fast_domain/db/bootstrap.py`
   - `ensure_postgres_running()`
   - `postgres_bootstrap_lifespan`
   - repom の `PostgresManager` と `generate()` を再利用
   - `SystemExit` / `TimeoutError` を `RuntimeError` に変換

3. pgAdmin 停止状態も起動対象に含めた
   - `config.pgadmin.container.enabled` の場合、pgAdmin container の running 状態も確認する
   - PostgreSQL が running でも pgAdmin が stopped なら compose `up -d` を再実行する

4. app lifecycle に統合した
   - `config.db.postgres_docker_auto_start = True` の場合に
     `postgres_bootstrap_lifespan` を自動登録
   - 登録順は repom lifecycle の後、Redis / Arq / task registry の前

5. 標準 config hook を更新した
   - `EXEC_ENV != "test"` で PostgreSQL Docker auto-start を有効化
   - `hook_config_runtime_check` と test 環境では無効化

6. guide を追加・更新した
   - `docs/guides/postgres_docker.md`
   - `docs/guides/README.md`
   - `docs/guides/config_hook.md`
   - `docs/guides/lifecycle_hooks_guide.md`

### 検証

```bash
poetry run pytest tests/unit_tests -q
```

結果: 645 passed, 6 skipped

## 関連ファイル

- `src/fast_domain/__init__.py`
- `src/fast_domain/config_hook.py`
- `src/fast_domain/arq/bootstrap.py`
- `src/fast_domain/run.py`
- `src/fast_domain/tasks/repom/postgres.py`
- `submod/repom/repom/postgres/manage.py`
- `submod/repom/repom/_/docker_manager.py`
- `submod/repom/repom/config.py`
- `docs/guides/README.md`
- `docs/guides/config_hook.md`
- `docs/guides/testing/README.md`

## 関連 Issue

- [#016: arq_redis_docker_automation](../completed/016_arq_redis_docker_automation.md)
- [#020: postgres_database_name_mismatch](../completed/020_postgres_database_name_mismatch.md)
- [#034: startup_hooks と lifespan の責務整理](../completed/034_startup_hooks_and_lifespan_policy.md)
- [#048: tasks.worker-start の Redis 自動起動対応](../completed/048_worker_start_redis_auto_bootstrap.md)
