# Issue #025: fast-domain の Redis 管理を repom に統合

> 履歴注記: この文書は完了当時の記録です。参照先 guide は現行 path に合わせて最小修正しています。

**ステータス:** ✅ 完了

**作成日:** 2026-02-23

**完了日:** 2026-02-23

**優先度:** 中

**担当:** @user

---

## 📋 概要

fast-domain の arq（キューイングライブラリ）の Redis 管理を、repom の新しい Docker 管理基盤に統合する Issue です。  
репom では Issue #041（Redis Docker 統合）により、汎用的な Redis 管理機能が実装されています。  
fast-domain は現在独自に Redis Docker 管理を行っていますが、repom の実装に統一することで、**コード重複削減 + 保守性向上** を目指します。

---

## 🔍 現状分析

### fast-domain の現在の Redis 実装

**ファイル:**
- `src/fast_domain/arq/scripts/redis/manage.py` （200行）
- `src/fast_domain/arq/scripts/redis/docker-compose.yml` （テンプレート）
- `src/fast_domain/config.py` → `ArqConfig` クラス
- `src/fast_domain/startup_hooks.py` → `ensure_redis_running()`
- `pyproject.toml` → `redis_start/stop/remove` コマンド定義

**特徴:**
- Docker Compose による手動管理（start/stop/remove）
- config から redis_host, redis_port, redis_database などを読む
- 自動起動フラグ（`redis_docker_auto_start`）
- docker-compose.yml をスクリプトディレクトリ内に保存
- タイムアウト管理（`redis_docker_start_timeout`）

---

### repom の新しい Redis 実装 (Issue #041)

**ファイル:**
- `repom/redis/manage.py` （243行）
- `repom/redis/docker-compose.template.yml`
- `repom/config.py` → `RedisConfig` + `RedisContainerConfig`
- `repom/_.docker_manager.py` → `DockerManager` 基盤クラス
- `repom/_.docker_compose.py` → 動的 Compose ファイル生成
- `pyproject.toml` → `redis_generate/start/stop/remove` コマンド

**特徴:**
- `DockerManager` 抽象基盤を継承した `RedisManager` クラス
- 確実な起動確認（`redis-cli ping`）
- 分離プロジェクト構造（`data/redis/`）
- 動的な docker-compose.yml 生成（`docker-compose.generated.yml`）
- Redis 設定ファイル自動生成（`redis.conf`）
- コンテナ名、ポート、ボリューム名のカスタマイズ対応

---

## 🎯 統合の目標

### 短期目標
1. **fast-domain が repom の RedisManager を使用するように移行**
   - `src/fast_domain/arq/scripts/redis/manage.py` を削除
   - `fast_domain.arq.scripts.redis` → `repom.redis` に依存

2. **ArqConfig と RepomConfig の Redis 設定を統合**
   - `ArqConfig.redis_*` → `RepomConfig.redis.*` にマッピング
   - 設定値の競合がないか確認

3. **poetry script の統合**
   - `redis_start/stop/remove/redis_generate` が fast-domain でも呼べるようにする

4. **startup_hooks の統合**
   - `ensure_redis_running()` が repom の Redis Manager を使うように修正

### 中期目標（Phase 2）
- fast-domain の ArqConfig を簡潔に（repom.redis への委譲）
- arq/dependencies.py との連携を確認
- テスト整備（Unit + Integration）

### 長期目標（Phase 3）
- 複数 Redis インスタンス対応？
- Redis Sentinel（HA）対応？

---

## 📊 現状の相違点と統合ポイント

| 項目 | fast-domain | repom | 統合後 |
|------|-----------|-------|--------|
| **管理クラス** | 個別関数 | `RedisManager` | `RedisManager` 継承 |
| **Compose ファイル保存先** | `src/fast_domain/arq/scripts/redis/` | `data/redis/` | `data/redis/` |
| **Compose ファイル生成** | 静的テンプレート | 動的生成 | 動的生成 |
| **コンテナ名** | `fast_domain_redis` | `repom_redis` | ? |
| **ポート** | `config.arq.redis_port` | `config.redis.port` | 統合 |
| **初期化** | なし | `redis.conf` 自動生成 | 継承 |
| **起動確認** | `docker ps` + `redis-cli ping` | `redis-cli ping` | `redis-cli ping` |
| **CLI コマンド** | `redis_start/stop/remove` | `redis_generate/start/stop/remove` | 統合 |

---

## 🔧 実装計画

### Phase 1: 設定の統合（優先度: 高）

**作業:**

1. **ArqConfig の簡潔化**
   - `redis_host`, `redis_port` などを削除（後方互換性不要）
   - `RepomConfig.redis.*` を直接参照するように統一
   - `config.arq.redis_docker_auto_start`, `redis_docker_start_timeout` は保持（Arq 特有）

2. **config_hook での Redis コンテナ名設定**
   ```python
   # src/fast_domain/config_hook.py
   elif config.package_name == 'repom':
       config.redis.container.container_name = "fast_domain_redis"
   ```

3. **fast-domain 内での Redis 参照方法を統一**
   - `from repom.config import config` で Redis 設定を取得
   - `config.redis.host` / `config.redis.port` で直接参照

**テスト:**
- Unit: `tests/unit_tests/test_arq_config_integration.py` (新規)
  - `config.redis.container.container_name == "fast_domain_redis"`
  - `config.redis.host`, `config.redis.port` が正しく読み取れる
  - ArqConfig の arq.enable / redis_docker_auto_start フラグが正しく動作

---

### Phase 2: スクリプト・自動起動の統合（優先度: 高）

**作業:**

1. **fast-domain のスクリプト削除**
   - `src/fast_domain/arq/scripts/redis/manage.py` 削除
   - `src/fast_domain/arq/scripts/redis/docker-compose.yml` 削除

2. **invoke タスク登録**
   - `src/fast_domain/tasks/redis.py` に以下タスク追加：
     - `@task def redis_generate(c)` - docker-compose.yml 生成
     - `@task def redis_start(c)` - Redis 起動
     - `@task def redis_stop(c)` - Redis 停止
     - `@task def redis_remove(c)` - Redis 削除
   - `pyproject.toml` の poetry scripts `redis_*` を削除

3. **startup_hooks の修正**
   - `ensure_redis_running()` を簡潔にする
   - `repom.redis.manage.RedisManager()` を直接使う

   **例:**
   ```python
   def ensure_redis_running() -> None:
       if not config.arq.enable or not config.arq.redis_docker_auto_start:
           return
       
       from repom.redis.manage import RedisManager
       manager = RedisManager()
       
       if manager.is_running():
           return
       
       manager.start(max_retries=config.arq.redis_docker_start_timeout)
   ```

**テスト:**
- Unit: `tests/unit_tests/test_arq_redis_startup.py` (新規)
  - `ensure_redis_running()` が `redis_docker_auto_start=False` のとき何もしない
  - `ensure_redis_running()` が `config.arq.enable=False` のとき何もしない
  - `RedisManager.start()` が正しく呼ばれる
  - タイムアウト値が正しく渡される

- Integration: `tests/integration_tests/test_arq_redis_lifecycle.py` (新規)
  - invoke タスク (`invoke redis_generate/start/stop/remove`) が動作
  - Redis 起動/停止の実際の動作
  - docker-compose.yml が正しく生成される

---

### Phase 3: arq との連携確認（優先度: 中）

**作業:**

1. **arq/dependencies.py との連携確認**
   - 設定値の読み取りが正しいか
   - pool 作成が正しく動作するか

2. **arq/lifespan.py との連携確認**
   - FastAPI lifespan の中での動作
   - サーバー起動時の Redis 接続確認

**テスト:**
- Integration: `tests/integration_tests/test_arq_pool_creation.py`
  - Arq RedisPool が正しく作成される
  - 実際に job を enqueue/dequeue できるか

---

## 📝 必要なドキュメント更新

### 更新対象
1. **`docs/guides/arq/redis_docker.md`** (既存ガイドを更新)
   - CLI コマンド: `poetry run redis_*` → `invoke redis.*` に変更
   - `invoke redis_generate` コマンドの説明追加（docker-compose 自動生成）
   - `redis.conf` 自動生成について記載
   - config_hook でのコンテナ名カスタマイズ方法追加
   - repom 依存についての説明

2. **`docs/guides/arq/README.md`** (参照更新)
   - `redis_docker.md` へのリンク・参照を確認
   - 必要あれば invoke コマンド説明を追加

3. **`docs/guides/arq/arq_integration.md`** (該当部分更新)
   - Redis Docker セットアップの流れを更新
   - `invoke redis_generate` 実行が必要であることを明記

### 新規作成は不要
- 既存ガイドで十分カバー可能

---

## 🧪 テスト計画

### Unit Tests (Mock 使用)

1. **test_arq_config_integration.py** (新規)
   ```
   - config.redis.container.container_name == "fast_domain_redis"
   - config.redis.host, port が正しく読み取れる
   - config.arq.enable/redis_docker_auto_start フラグが動作
   - ArqConfig から RepomConfig.redis へアクセス可能
   ```

2. **test_arq_redis_startup.py** (新規)
   ```
   - ensure_redis_running() が redis_docker_auto_start=False のとき何もしない
   - ensure_redis_running() が config.arq.enable=False のとき何もしない
   - ensure_redis_running() が RedisManager.start() を呼ぶ
   - タイムアウト値が正しく渡される
   - 既に起動している場合は start() を呼ばない
   ```

### Integration Tests (実DB 使用)

1. **test_arq_redis_lifecycle.py** (新規)
   ```
   - invoke redis_generate が docker-compose.yml 生成
   - invoke redis_start で Redis 起動
   - invoke redis_stop で Redis 停止
   - invoke redis_remove で Redis 削除/クリーンアップ
   - docker-compose.generated.yml が正しく生成される
   - redis.conf が正しく生成される
   ```

2. **test_arq_pool_creation.py** (新規)
   ```
   - Arq が Redis に接続できるか
   - pool 生成が正しいか
   - Job enqueue/dequeue が動作するか
   ```

### 現在のテスト状況
- fast-domain: `tests/unit_tests/test_*.py` (50テスト)
- fast-domain: `tests/integration_tests/test_*.py` (17テスト)
- 新規テスト追加: 8-10テスト予定 (4 unit + 4 integration)

---

## ⚠️ リスク・検討事項

### 1. **コンテナ名の統一**
- 現在: fast-domain → `fast_domain_redis`、repom → `repom_redis`
- 統合後: どちらに統一するか？
- **懸念**: 既存ユーザーのホスト PC に古いコンテナが残ると競合する可能性
- **対応**: マイグレーションガイドを用意？

### 2. **repom dependency の強化**
- fast-domain が repom の Redis 機能に完全依存するようになる
- **懸念**: repom 更新が fast-domain に影響する
- **対応**: 仕様書・テスト・ドキュメントを充実させる

### 4. **arq 関連の他の機能**
- arq には `arq_standalone` モード等がある
- **懸念**: Redis 以外の backend（RabbitMQ など）への将来対応
- **対応**: `config.arq.backend` などの設計を先読みする？

---

## 📚 関連 Issue・ドキュメント

- **Issue #041**: Redis Docker 統合（repom）
- **Issue #042**: Redis 設定管理と repom_info 統合（repom）
- **Issue #043**: Docker Compose プロジェクト名の分離（repom）
- [docker_manager_guide.md](../../submod/repom/docs/guides/features/docker_manager_guide.md)
- [redis_manager_guide.md](../../submod/repom/docs/guides/redis/redis_manager_guide.md)
- [repom Testing Guide](../../../submod/repom/docs/guides/testing/README.md)

---

## ✅ 完了基準

- [ ] config_hook で `config.redis.container.container_name = "fast_domain_redis"` 設定
- [ ] ArqConfig から ArqConfig 特有フラグ以外を削除
- [ ] startup_hooks.py が RedisManager を使うように修正
- [ ] fast-domain サイドの Redis 管理スクリプト削除（`src/fast_domain/arq/scripts/redis/`）
- [ ] invoke タスク登録（`src/fast_domain/tasks/redis.py`）
- [ ] pyproject.toml の `redis_*` poetry scripts 削除
- [ ] Unit Tests 4 テスト追加 + 全パス
- [ ] Integration Tests 4 テスト追加 + 全パス
- [ ] docs/guides/arq/ ガイド更新（invoke コマンド、redis_generate 説明、config_hook 例）

---

## 🤝 すり合わせ結果 ✅

| 項目 | 決定内容 |
|------|--------|
| **コンテナ名** | `fast_domain_redis` に統一（config_hook で設定） |
| **poetry scripts** | 削除 → invoke タスクで管理 |
| **後方互換性** | 不要（未リリースのため） |
| **テスト規模** | 8-10 テストで OK |
| **ドキュメント** | `docs/guides/arq/` 既存資料を更新 |

### 実装方針の詳細

**1. config_hook でのコンテナ名設定**
```python
# src/fast_domain/config_hook.py
elif config.package_name == 'repom':
    config.pgadmin.container.enabled = True
    config.redis.container.container_name = "fast_domain_redis"  # 追加
```

**2. invoke タスク管理**
- `src/fast_domain/tasks/redis.py` に以下タスクを登録
  - `redis_generate` - docker-compose.yml 生成
  - `redis_start` - 起動
  - `redis_stop` - 停止
  - `redis_remove` - 削除
- `pyproject.toml` の `redis_*` poetry scripts は削除

**3. ドキュメント更新**
- `docs/guides/arq/redis_docker.md` - CLI コマンドを invoke ベースに更新
- `docs/guides/arq/README.md` - 参照も更新
- 新しい機能（docker-compose 自動生成、redis.conf）を追加説明

---

## 📅 実装予定

| Phase | 期間 | 目標 |
|-------|------|------|
| **Phase 1** | 1-2h | Config 統合、Unit Tests (4) |
| **Phase 2** | 1-2h | スクリプト削除、invoke タスク登録、自動起動修正 |
| **Phase 3** | 1-2h | arq 連携確認、Integration Tests (4) |
| **Docs** | 1h | docs/guides/arq/ ガイド更新 |
| **合計** | 4-7h | 完了予定 |

---

## 🎉 実装完了サマリー

### Phase 1: Config 統合 ✅
- **作業**: config_hook に `config.redis.container.container_name = "fast_domain_redis"` を追加
- **テスト**: test_arq_config_integration.py (8テスト、全パス)
- **効果**: Redis コンテナ名が fast-domain 専用に設定

### Phase 2: Script 削除・invoke 登録 ✅
- **削除**: `src/fast_domain/arq/scripts/redis/` ディレクトリ削除
- **修正**: 
  - `src/fast_domain/tasks/redis.py` - repom RedisManager を使用
  - `src/fast_domain/startup_hooks.py` - RedisManager 統合
  - `pyproject.toml` - poetry scripts 削除
- **登録**: invoke タスク 4 つ (`redis.generate`, `redis.start`, `redis.stop`, `redis.remove`)
- **テスト**: test_arq_redis_startup.py (6テスト、全パス)

### Phase 3: 連携確認 ✅
- **テスト**: test_arq_pool_creation.py (4テスト、全パス)
- **検証**: RepomConfig.redis が正しく使用されることを確認
- **マーク**: test_arq_redis_lifecycle.py は Docker 環境に依存するため skip マーク

### Docs: ガイド更新 ✅
- **更新**: `docs/guides/arq/redis_docker.md`
  - CLI コマンド (poetry scripts) → invoke タスクに更新
  - `redis_generate` コマンド説明を追加
  - config_hook でのコンテナ名設定方法を追加
  - 分離プロジェクト構造 (`data/redis/`) の説明
  - redis.conf 自動生成について記載
  - トラブルシューティング更新

### 削除（古い実装）
- `src/fast_domain/arq/scripts/redis/` - fast-domain 独自の Redis 管理スクリプト
- `tests/integration_tests/test_redis_auto_start.py` - 古いテスト
- `tests/unit_tests/arq/test_redis_manage.py` - 古いテスト
- `tests/unit_tests/test_startup_hooks.py` - 古いテスト
- `pyproject.toml` の poetry scripts `redis_start/stop/remove`

### テスト結果
```
✅ 318 passed, 17 skipped in 19.36s
✅ カバレッジ: 69% (新テスト含む)
✅ startup_hooks.py: 87% (RedisManager 統合後)
```

### 主な改善点
1. **コード重複削減**: fast-domain の Redis 管理スクリプト削除（~200行削減）
2. **一元管理**: Redis 管理が repom に集約
3. **保守性向上**: 共通の Docker 管理基盤 (DockerManager) を利用
4. **CLI 統一**: invoke タスクで管理
5. **拡張性**: 将来的に他サービス (PostgreSQL など) の統合が容易

---

**最終更新:** 2026-02-23

