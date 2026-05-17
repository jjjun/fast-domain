# Issue: PostgreSQL / Redis Docker auto-start ロジックを repom に集約する

## ステータス
- **作成日**: 2026-05-17
- **優先度**: 中
- **複雑度**: 中

## 問題説明

fast-domain の bootstrap モジュール 2 つが、Docker コンテナの状態確認・生成・起動・readiness 待機のロジックを実装している。両方とも参照しているのは repom の API（`repom.postgres.manage` / `repom.redis.manage` / `repom._.docker_manager`）と repom の config（`repom.config.pgadmin`）だけで、FastAPI 依存は外側の `@asynccontextmanager` ラッパだけである。

- [src/fast_domain/db/bootstrap.py:43-78](../../../src/fast_domain/db/bootstrap.py#L43-L78) (`ensure_postgres_running`)
- [src/fast_domain/arq/bootstrap.py:27-52](../../../src/fast_domain/arq/bootstrap.py#L27-L52) (`ensure_redis_running`)

両者で共通している処理:

1. `manager.is_running()` でコンテナ状態確認（`FileNotFoundError` / `RuntimeError` 個別ハンドリング）
2. （Postgres 側のみ）pgAdmin 同時起動判定 `_is_pgadmin_running()`
3. `manager.wait_for_service` の `max_retries` を設定値で差し替える monkey patch
4. `generate()` → `manager.start()`
5. `TimeoutError` / `SystemExit` を `RuntimeError` に正規化

### 問題点

- `wait_for_service` の readiness timeout を monkey patch で渡している（[src/fast_domain/db/bootstrap.py:21-25](../../../src/fast_domain/db/bootstrap.py#L21-L25) と [src/fast_domain/arq/bootstrap.py:20-24](../../../src/fast_domain/arq/bootstrap.py#L20-L24)）。repom 側に timeout 引数を持たせるべき責務。
- pgAdmin の `enabled` 判定と `DockerCommandExecutor.is_container_running` 呼び出し（[src/fast_domain/db/bootstrap.py:28-40](../../../src/fast_domain/db/bootstrap.py#L28-L40)）は repom の container 概念に密結合しており、repom 側の知識。
- 同じ「あれば再利用 / 無ければ起動」パターンを 2 機能で個別に書いている。
- 他 consumer (mine-py 等) で同じことをやる場合、また同じコードを書く必要がある。

## 期待される動作

repom 側で高レベルの「ensure_running」API を公開し、fast-domain は lifespan ラッパだけを残す。

### repom 側に追加する API（提案）

```python
# repom/postgres/manage.py
def ensure_running(
    *,
    timeout_seconds: int = 30,
    include_pgadmin: bool = True,
) -> None:
    """PostgreSQL（および pgadmin が enabled なら pgadmin）を必要なら生成・起動する。

    すでに両方 running なら何もしない。
    起動失敗時は RuntimeError を投げる。
    """

# repom/redis/manage.py
def ensure_running(*, timeout_seconds: int = 30) -> None:
    """Redis コンテナを必要なら生成・起動する。"""
```

### fast-domain 側の差分

```python
# src/fast_domain/db/bootstrap.py
def ensure_postgres_running() -> None:
    if not fast_domain_config.db.postgres_docker_auto_start:
        return
    if repom_config.db_type != "postgres":
        return
    from repom.postgres.manage import ensure_running
    ensure_running(timeout_seconds=fast_domain_config.db.postgres_docker_start_timeout)

# src/fast_domain/arq/bootstrap.py
def ensure_redis_running() -> None:
    if not config.arq.enable:
        return
    if not config.arq.redis_docker_auto_start:
        return
    from repom.redis.manage import ensure_running
    ensure_running(timeout_seconds=config.arq.redis_docker_start_timeout)
```

lifespan の `@asynccontextmanager` ラッパだけ fast-domain に残し、Docker ライフサイクルの知識はすべて repom に集約する。

## 実装計画

1. repom 側 proposal を起票し、以下を合意する:
   - `repom.postgres.manage.ensure_running(timeout_seconds, include_pgadmin)` の追加
   - `repom.redis.manage.ensure_running(timeout_seconds)` の追加
   - pgAdmin 状態確認ヘルパー（`_is_pgadmin_running` 相当）を repom 側に内部化
   - `manager.wait_for_service(max_retries=...)` を `wait_for_service(timeout_seconds=...)` 等の named arg に正規化
2. repom 側変更がリリースされた後、fast-domain で:
   - [src/fast_domain/db/bootstrap.py](../../../src/fast_domain/db/bootstrap.py) を `ensure_running` 呼び出しベースに書き換え
   - [src/fast_domain/arq/bootstrap.py](../../../src/fast_domain/arq/bootstrap.py) を同様に書き換え
   - `_start_postgres_manager` / `_start_redis_manager` / `_is_pgadmin_enabled` / `_is_pgadmin_running` を削除
3. lifespan 関数 (`postgres_bootstrap_lifespan` / `redis_bootstrap_lifespan`) は維持
4. テスト:
   - `tests/unit_tests/db/` および `tests/unit_tests/arq/` の bootstrap 関連テストを `ensure_running` mock ベースに更新
   - PostgreSQL 自動起動の runtime 確認は [docs/issues/completed/110_postgres_pgadmin_auto_start.md](../completed/110_postgres_pgadmin_auto_start.md) のシナリオを再実行

## 完了基準

- fast-domain の `bootstrap.py` 2 ファイル合計が大幅に縮減（目安: 各 ≤ 20 行）
- `_is_pgadmin_running` / `_start_*_manager` / monkey patch 系の private helper が fast-domain 側に存在しない
- repom 側 `ensure_running` API が public として guide に記載されている
- 既存の `postgres_docker_auto_start` / `redis_docker_auto_start` 挙動が変わらず再現できる（手動確認）
- `uv run pytest` が green

## 関連ドキュメント

- fast-domain: [src/fast_domain/db/bootstrap.py](../../../src/fast_domain/db/bootstrap.py)
- fast-domain: [src/fast_domain/arq/bootstrap.py](../../../src/fast_domain/arq/bootstrap.py)
- fast-domain: [src/fast_domain/db/config.py](../../../src/fast_domain/db/config.py)
- fast-domain: [src/fast_domain/arq/config.py](../../../src/fast_domain/arq/config.py)
- 関連 issue: [#110 PostgreSQL / pgAdmin のサーバ起動時 Docker 自動起動](../completed/110_postgres_pgadmin_auto_start.md)
- 関連 issue: [#048 tasks.worker-start の Redis 自動起動対応](../completed/048_worker_start_redis_auto_bootstrap.md)
- 起票予定 proposal: `docs/proposals/026_repom_ensure_running_api_for_docker_services.md`
