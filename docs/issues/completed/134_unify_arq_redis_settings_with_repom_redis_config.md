# Issue: ArqConfig の Redis 接続フィールドを repom.config.redis に一本化する

## ステータス
- **作成日**: 2026-05-17
- **優先度**: 高
- **複雑度**: 低

## 問題説明

`ArqConfig` が `redis_host` / `redis_port` / `redis_database` を独自フィールドとして保持しており、`repom.config.RedisConfig` と二重定義になっている。

- [src/fast_domain/arq/config.py:11-13](../../../src/fast_domain/arq/config.py#L11-L13)
- repom: `repom/config.py::RedisConfig`

この二重化は config_hook 側のコメントでも明示されている:

```python
# src/fast_domain/config_hook.py:48-52
# Note: arq と repom は同じ Redis コンテナを共有します。
# ポート番号を変更する場合は、両方を同じ値に設定してください。
config.arq.redis_port = 6381  # repomと同じポート（Docker: 6381:6379）
```

実際に [src/fast_domain/config_hook.py:88-89](../../../src/fast_domain/config_hook.py#L88-L89) では:

```python
config.redis.container.container_name = "fast_domain_redis"
config.redis.port = 6381
```

と `repom.config.redis.port` 側にも同じ値を設定している。

### 影響

- Redis コンテナは 1 つしか動いていないのに、接続情報の真実が 2 箇所にある（`arq.redis_port` と `repom.redis.port`）。
- ポート番号や host を変更する際に 2 箇所同期しないと runtime で接続失敗する。
- [src/fast_domain/arq/dependencies.py:68-72](../../../src/fast_domain/arq/dependencies.py#L68-L72) は `config.arq.redis_*` を参照しており、`repom.config.redis.*` を参照していない。consumer 側が `repom.redis.port` だけ変えても arq に伝播しない。

## 期待される動作

`ArqConfig` から Redis 接続フィールドを廃止し、arq の Redis 接続は `repom_config.redis.*` を単一の真実とする。

### 残すべき / 削るべき設定

```python
# src/fast_domain/arq/config.py（提案）
@dataclass
class ArqConfig:
    enable: bool = field(default=False)
    # ↓ 以下を削除
    # redis_host: str = field(default="localhost")
    # redis_port: int = field(default=6379)
    # redis_database: int = field(default=0)
    redis_docker_auto_start: bool = field(default=False)
    redis_docker_start_timeout: int = field(default=30)
    worker_module: str = field(default="fast_domain.arq.worker.WorkerSettings")
    cron_enabled: bool = field(default=True)
    definition_packages: str | list[str] | None = field(default=None)
```

Docker auto-start 関連設定（`redis_docker_auto_start` / `redis_docker_start_timeout`）は arq 機能の有効化に紐づくため残す。

### 参照側の置換

```python
# src/fast_domain/arq/dependencies.py
from repom.config import config as repom_config

redis_settings = RedisSettings(
    host=repom_config.redis.host,
    port=repom_config.redis.port,
    database=repom_config.redis.database,
)
```

`worker_builder.py` や `lifespan.py` 等で同様の参照箇所があれば置き換える。

## 実装計画

1. arq の Redis 接続参照箇所を洗い出す:
   - `src/fast_domain/arq/dependencies.py`
   - `src/fast_domain/arq/worker_builder.py`
   - `src/fast_domain/arq/lifespan.py`
   - `src/fast_domain/arq/worker.py` 等
2. すべて `repom_config.redis.*` 経由に置換
3. [src/fast_domain/arq/config.py](../../../src/fast_domain/arq/config.py) から `redis_host` / `redis_port` / `redis_database` を削除
4. [src/fast_domain/config_hook.py:48-52](../../../src/fast_domain/config_hook.py#L48-L52) の `config.arq.redis_port = 6381` 行とコメントを削除し、`config.redis.port = 6381` のみ残す
5. consumer project (mine-py 等) で `config.arq.redis_*` を参照しているコードを proposal で通知する
6. テスト:
   - `tests/unit_tests/arq/` の Redis 接続周り fixture が `repom.config.redis` 経由になっていることを確認
   - `uv run pytest` が green
   - arq worker の起動と Redis pool 作成が runtime で正常動作することを確認

## 完了基準

- `ArqConfig` に `redis_host` / `redis_port` / `redis_database` フィールドが存在しない
- arq 関連コードの Redis 接続情報がすべて `repom_config.redis.*` 経由
- config_hook で Redis ポート設定が `config.redis.port` 1 箇所のみ
- consumer 向け migration ノートが proposal として記載されている
- `uv run pytest` が green

## 関連ドキュメント

- fast-domain: [src/fast_domain/arq/config.py](../../../src/fast_domain/arq/config.py)
- fast-domain: [src/fast_domain/arq/dependencies.py](../../../src/fast_domain/arq/dependencies.py)
- fast-domain: [src/fast_domain/config_hook.py](../../../src/fast_domain/config_hook.py)
- 関連 issue: [#017 redis_port_hardcoded_values](../completed/017_redis_port_hardcoded_values.md)
- 関連 issue: [#025 fast_domain_redis_repom_integration](../completed/025_fast_domain_redis_repom_integration.md)
- 関連 issue: [#046 ArqConfig の未使用設定と runtime 表示の整理](../completed/046_arq_config_dead_fields_and_runtime_cleanup.md)
- 起票予定 proposal: `docs/proposals/027_mine_py_arq_redis_settings_via_repom_config.md`
