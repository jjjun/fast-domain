# Issue #016: Arq Redis Docker 自動化と起動連携

## ステータス
- **作成日**: 2026-02-13
- **優先度**: 中
- **複雑度**: 中
- **状態**: 完了
- **完了日**: 2026-02-13

## 問題説明

arq 利用時の Redis について、以下が手作業で分散している:
- Redis の用意（Docker）
- 接続確認（ping/health）
- 起動/停止の運用
- API サーバ起動時の Redis 起動連携

fast-domain 側で一連の運用をまとめて提供し、開発体験を統一したい。

## 期待される動作

1. **Redis の Docker セットアップが自動化される**
   - `poetry run redis_start` で Redis コンテナが起動する
   - `poetry run redis_stop` で停止できる
  - `poetry run fast-domain-info` で状態/疎通を確認できる

2. **Redis 接続の確認が簡単にできる**
   - CLI/関数で ping 実行
   - 失敗時の原因がログで分かる

3. **API サーバ起動時に Redis 起動を連携できる**
   - `config.arq.enable=True` のときに設定で自動起動オプション
   - 自動起動しない場合は既存のエラー挙動を維持

## 実装計画

### Phase 1: Redis Docker 管理スクリプト ⏳
**目標**: Redis の起動/停止を Docker で自動化

- [x] ディレクトリ構造の作成
  - `src/fast_domain/arq/scripts/redis/` を作成
  - repom の `scripts/postgresql/` と構造を揃える
- [x] `src/fast_domain/arq/scripts/redis/manage.py` の作成
  - `start()` - Redis コンテナを起動
  - `stop()` - Redis コンテナを停止
  - `status()` - Redis の状態確認
  - `wait_for_redis()` - 起動待機（タイムアウト付き）
  - subprocess で `docker-compose` を実行
- [x] `src/fast_domain/arq/scripts/redis/docker-compose.yml` の追加
  - コンテナ名: `fast_domain_redis`
  - ポート: `6379:6379`
  - ボリューム: `redis_data`
  - healthcheck: `redis-cli ping`
- [x] Poetry scripts の追加
  - `redis_start` → `fast_domain.arq.scripts.redis.manage:start`
  - `redis_stop` → `fast_domain.arq.scripts.redis.manage:stop`
  - `redis_remove` → `fast_domain.arq.scripts.redis.manage:remove`

**完了基準**:
- `poetry run redis_start/stop/status` が動作する
- healthcheck が正常に機能する
- repom の postgres 管理と同じ構造になっている

---

### Phase 2: fast-domain-info コマンドの追加 ⏳
**目標**: repom_info と同様の設定情報表示（Redis 接続状態含む）

- [x] `src/fast_domain/scripts/fast_domain_info.py` の作成
  - `display_config()` - 設定情報を表示
  - `get_arq_info()` - Arq/Redis 設定を取得
  - `test_redis_connection()` - Redis 接続テスト（repom_info の postgres テストを参考）
  - 表示項目:
    - Basic Paths (root_path, data_path, upload_path)
    - Database Configuration (repom 経由)
    - Arq Configuration (enable, redis_host, redis_port, redis_database)
    - Redis Connection Test (接続状態、エラーメッセージ)
    - Environment (EXEC_ENV, CONFIG_HOOK)
- [x] Poetry scripts に追加
  - `fast-domain-info` → `fast_domain.scripts.fast_domain_info:main`
- [x] Redis 接続テスト機能
  - `get_redis_pool()` + `ping()` を使用
  - タイムアウト: 3秒
  - 結果: `✓ Connected` / `✗ Failed: <error>`

**完了基準**:
- `poetry run fast-domain-info` で設定情報が表示される
- Redis 接続状態が一目で分かる
- repom_info と同じような見た目と構造

---

### Phase 3: API サーバ起動前の Redis 自動起動 ⏳
**目標**: API サーバ起動時に Redis を自動起動（オプション）

- [x] `ArqConfig` にフラグを追加
  - `redis_docker_auto_start: bool = False` - 自動起動を有効化
  - `redis_docker_start_timeout: int = 30` - 起動待機タイムアウト（秒）
- [x] `src/fast_domain/startup_hooks.py` の作成
  - `ensure_redis_running()` - Redis が起動していなければ起動
  - `ensure_postgres_running()` - （将来実装）PostgreSQL 自動起動
  - フックの登録パターンを確立
- [x] `fast_domain.run:main` の修正
  - uvicorn 起動前に `ensure_redis_running()` を呼び出す
  - `config.arq.enable and config.arq.redis_docker_auto_start` の場合のみ
  - Docker 不在時のエラーメッセージ
  - reload 時の重複起動を回避（プロセスチェック）
- [x] 既存の `arq_lifespan` との整理
  - lifespan の ping はそのまま維持（接続確認として機能）
  - 起動フックは run.py で完結

**完了基準**:
- `config.arq.redis_docker_auto_start=True` でサーバ起動時に Redis が起動する
- reload 時に重複起動しない
- 将来の postgres 自動起動と同じパターンで実装されている

---

### Phase 4: テスト/ドキュメント ⏳
**目標**: 実装内容のテストとドキュメント整備

- [x] Unit Tests
  - `test_redis_manage.py` - docker 起動コマンドの呼び出し（subprocess Mock）
  - `test_fast_domain_info.py` - 情報表示のテスト
  - `test_startup_hooks.py` - 起動フックのテスト
- [x] Integration Tests（任意）
  - `USE_REAL_REDIS=true` で Docker Redis と連携
  - 既存の `test_arq_integration.py` を拡張
- [x] ドキュメント更新
  - `/docs/guides/arq/arq_integration.md` - Arq 基本ガイド
  - `/docs/guides/arq/redis_docker.md` - Redis Docker 管理を追加
  - README.md - `fast-domain-info` の使い方を追加
  - redis_docker_auto_start の設定例を追加

**完了基準**:
- 全テストが成功する
- ドキュメントが最新の状態になっている
- 使い方が明確で分かりやすい

## 完了基準

- `poetry run redis_start/stop/status` が動作する
- `poetry run fast-domain-info` で Redis 接続状態を確認できる
- API サーバ起動時に Redis 自動起動が可能（オプション）
- 起動フックパターンが確立され、将来の postgres 自動起動に対応可能
- ドキュメントが更新され、使い方が明確

## 成果

- Redis Docker 管理コマンドを追加（start/stop/status）
- `fast-domain-info` で Redis 接続状態を可視化
- API 起動前の Redis 自動起動フックを実装
- Unit/Integration テスト追加と実行完了

## 関連ドキュメント

- [Arq Redis Pool 統合ガイド](../../guides/arq/arq_integration.md)
- [Redis Docker Automation Guide](../../guides/arq/redis_docker.md)
- [repom PostgreSQL Docker 管理](../../../submod/repom/repom/scripts/postgresql/manage.py)
- [repom_info スクリプト](../../../submod/repom/repom/scripts/repom_info.py) - 参考実装
- [Architecture Vision](../../guides/architecture_vision.md)

## 技術的な参考資料

### repom の postgres 管理構造

```
submod/repom/repom/scripts/
├── postgresql/
│   ├── __init__.py
│   ├── manage.py           # start/stop/wait_for_postgres
│   ├── docker-compose.yml  # PostgreSQL コンテナ定義
│   └── init/               # 初期化スクリプト
└── repom_info.py           # 設定情報表示（接続テスト含む）
```

### fast-domain の構造（実装後）

```
src/fast_domain/
├── arq/
│   ├── scripts/
│   │   └── redis/
│   │       ├── __init__.py
│   │       ├── manage.py           # start/stop/wait_for_redis
│   │       └── docker-compose.yml  # Redis コンテナ定義
│   ├── dependencies.py
│   └── lifespan.py
├── scripts/
│   ├── fast_domain_info.py  # 設定情報表示（Redis 接続テスト含む）
│   └── create_user.py
├── startup_hooks.py         # API サーバ起動前フック（新規）
└── run.py                   # uvicorn 起動（フック呼び出しを追加）
```

## 設計上の検討事項

### Q1: Docker compose の配置場所
- **選択肢A**: `src/fast_domain/arq/scripts/redis/docker-compose.yml` ✅
- **選択肢B**: `scripts/redis/docker-compose.yml`（プロジェクトルート）
- **決定**: A（repom の postgres 管理と構造を揃える）

### Q2: 自動起動のタイミング
- **選択肢A**: `fast_domain.run:main` で uvicorn 起動前 ✅
- **選択肢B**: `arq_lifespan` の起動時フック内
- **決定**: A（reload 時の重複起動を避けやすい）
- **理由**: 将来的に repom の postgres 自動起動も同じ場所で実装予定。起動フックパターンを確立。

### Q3: 接続チェックの公開方法
- **選択肢A**: 関数のみ提供（`check_redis_connection()`）
- **選択肢B**: `fast-domain-info` コマンドで統合表示 ✅
- **決定**: B（repom_info を参考に、設定と接続状態を一箇所で確認）
- **理由**: 運用とデバッグが容易。repom との一貫性。

### Q4: 起動フックの実装場所
- **新規ファイル**: `src/fast_domain/startup_hooks.py`
- **内容**:
  - `ensure_redis_running()` - Redis 自動起動
  - `ensure_postgres_running()` - （将来実装）PostgreSQL 自動起動
- **呼び出し**: `fast_domain.run:main` で uvicorn 起動前に実行
- **利点**: 起動フックが一箇所に集約され、将来の拡張が容易

