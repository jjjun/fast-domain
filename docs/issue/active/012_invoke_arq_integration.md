# Issue #012: Invoke と arq の統合

## ステータス
- **作成日**: 2025-12-29
- **優先度**: 中
- **複雑度**: 中
- **状態**: Phase 1 - 設計・計画中

## 問題説明

mine-py プロジェクトでは、invoke を使ってタスクファイルを実行する仕組みを導入したい。これらの invoke タスクを、fast-domain の arq タスクスケジューラを使って定期実行できるようにする必要がある。

現在の fast-domain の arq 統合は、オンデマンドのジョブキュー（`redis.enqueue_job()`）のみをサポートしており、cron による定期実行機能がない。

## 期待される動作

### ユースケース

```python
# mine-py/tasks.py (invoke タスク定義)
from invoke import task

@task
def cleanup_old_files(c):
    """古いファイルを削除"""
    print("Cleaning up old files...")
    # 実装

@task
def generate_report(c):
    """レポート生成"""
    print("Generating report...")
    # 実装
```

```python
# mine-py/src/mine_py/worker.py
from fast_domain.arq import create_invoke_task, WorkerSettings

# invoke タスクを arq タスクに変換
cleanup_task = create_invoke_task('cleanup-old-files')
report_task = create_invoke_task('generate-report')

class MineWorkerSettings(WorkerSettings):
    cron_jobs = [
        # 毎日午前3時にクリーンアップ
        cron(cleanup_task, hour=3, minute=0),
        
        # 毎週月曜日の午前9時にレポート生成
        cron(report_task, day_of_week=1, hour=9, minute=0),
    ]
```

## 実装計画

### Phase 1: Invoke 実行環境の構築 ⏳
**目標**: invoke タスクを arq から実行できる基本的な仕組みを作る

- [ ] `create_invoke_task()` ヘルパー関数の実装
  - invoke タスクを非同期で実行するラッパー
  - `run_in_executor()` を使って同期的な invoke を非同期実行
  - エラーハンドリング
- [ ] 単体テストの作成
  - invoke タスクの実行テスト
  - エラーケースのテスト
- [ ] ドキュメント作成
  - 基本的な使い方
  - サンプルコード

**完了基準**:
- invoke タスクを arq タスクから実行できる
- 単体テストが成功する
- 基本的なドキュメントが整備される

---

### Phase 2: タスク実行ログのDB保存 ⏳
**目標**: タスクの実行履歴を追跡可能にする

- [ ] TaskLog モデルの設計・実装
  - タスク名、実行時刻、ステータス、エラーメッセージ、実行時間
  - 関連: fast_domain.auth モジュールのように組み込みモデルとして提供
- [ ] ログ記録機能の実装
  - タスク実行前後でログを記録
  - 成功・失敗の記録
  - 実行時間の計測
- [ ] ログ取得APIの実装
  - `GET /api/task-logs` - ログ一覧取得
  - フィルタリング（タスク名、ステータス、期間）
  - ページネーション
- [ ] 統合テストの作成
  - ログ記録のテスト
  - ログ取得APIのテスト
- [ ] ドキュメント更新
  - TaskLog モデルの説明
  - ログAPI仕様

**完了基準**:
- タスク実行ログがDBに保存される
- ログ取得APIが動作する
- 統合テストが成功する

---

### Phase 3: Cron スケジューラの統合 ⏳
**目標**: arq の cron 機能を使って定期実行を可能にする

- [ ] WorkerSettings クラスの実装
  - cron_jobs 設定のサポート
  - Redis 設定の統合（`config.arq`）
  - 柔軟な設定オプション
- [ ] Worker 起動コマンドの実装
  - CLI コマンド（`poetry run worker` など）
  - Worker の設定読み込み
  - Graceful shutdown
- [ ] 設定システムの拡張
  - `config.arq.worker_module` - worker 定義の場所
  - `config.arq.cron_enabled` - cron 機能の有効化
- [ ] 統合テストの作成
  - Worker の起動・停止テスト
  - Cron job の実行テスト（モック時間使用）
- [ ] ドキュメント作成
  - Worker の設定方法
  - Cron スケジュール記法
  - デプロイメントガイド

**完了基準**:
- Cron スケジュールでタスクが実行される
- Worker コマンドが動作する
- 統合テストが成功する
- デプロイメントドキュメントが整備される

---

### Phase 4: 高度な機能（将来の拡張）
- [ ] タスクのリトライ設定
- [ ] タスクのタイムアウト設定
- [ ] タスクの手動トリガーAPI
- [ ] タスク実行のキャンセル機能
- [ ] Web UI でのログ閲覧

## 技術的な課題

### 1. Invoke の同期実行と arq の非同期実行の統合
- **問題**: invoke は同期的、arq は非同期フレームワーク
- **解決策**: `loop.run_in_executor()` で invoke を別スレッドで実行

### 2. タスクファイルの動的読み込み
- **問題**: mine-py の tasks.py をどう読み込むか
- **解決策**: 設定で `task_file_path` を指定、動的 import

### 3. エラーハンドリングとログ
- **問題**: invoke タスクのエラーをどう捕捉するか
- **解決策**: try-except でラップ、TaskLog に記録

### 4. Worker のデプロイメント
- **問題**: Worker プロセスをどう管理するか
- **解決策**: systemd, Docker, supervisord などのガイド提供

## 関連ドキュメント

- [arq Documentation](https://arq-docs.helpmanual.io/)
- [invoke Documentation](https://www.pyinvoke.org/)
- [fast-domain arq module](../../../src/fast_domain/arq/)
- [Architecture Vision](../../guides/architecture_vision.md)

## 設計上の検討事項

### Q1: invoke タスクの定義場所
- **選択肢A**: mine-py/tasks.py（プロジェクトルート）
- **選択肢B**: mine-py/src/mine_py/tasks.py（パッケージ内）
- **推奨**: 選択肢A（invoke の慣習に従う）

### Q2: fast-domain のサポート範囲
- **選択肢A**: 完全な統合（Worker, TaskLog, API すべて提供）
- **選択肢B**: 最小限のヘルパーのみ（`create_invoke_task()` のみ）
- **推奨**: 選択肢A（フレームワークとして一貫性のある機能提供）

### Q3: 設定方法
- **選択肢A**: Python コード（worker.py で WorkerSettings 定義）
- **選択肢B**: YAML/JSON 設定ファイル
- **推奨**: 選択肢A（柔軟性と型安全性）+ B（オプションとして設定ファイルもサポート）

## 参考コード

### arq Worker の基本構造

```python
# arq Worker の例
from arq import cron
from arq.connections import RedisSettings

async def my_task(ctx):
    """定期実行されるタスク"""
    print("Running task...")

class WorkerSettings:
    functions = [my_task]
    
    cron_jobs = [
        cron(my_task, hour=3, minute=0),  # 毎日午前3時
    ]
    
    redis_settings = RedisSettings(
        host='localhost',
        port=6379,  # 例: config_hook.py で設定した値と合わせる
    )
```

### invoke + arq の統合例

```python
# fast-domain が提供する統合ヘルパー（案）
from fast_domain.arq import create_invoke_task
import asyncio

def create_invoke_task(task_name: str, task_file: str = 'tasks.py'):
    """invoke タスクを arq タスクに変換"""
    async def wrapper(ctx):
        def _run():
            from invoke import Context
            c = Context()
            c.run(f'invoke -f {task_file} {task_name}')
        
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, _run)
    
    wrapper.__name__ = f'invoke_{task_name}'
    return wrapper
```

## 完了基準

### Phase 1
- [ ] `create_invoke_task()` が実装されている
- [ ] invoke タスクを arq から実行できる
- [ ] 単体テストが成功する（テストカバレッジ 80%以上）

### Phase 2
- [ ] TaskLog モデルが実装されている
- [ ] タスク実行ログがDBに保存される
- [ ] ログ取得APIが動作する
- [ ] 統合テストが成功する（テストカバレッジ 75%以上）

### Phase 3
- [ ] WorkerSettings が実装されている
- [ ] Cron スケジュールでタスクが実行される
- [ ] Worker 起動コマンドが動作する
- [ ] 統合テストが成功する（テストカバレッジ 75%以上）
- [ ] デプロイメントドキュメントが完成している

### 全体
- [ ] 全テストが成功する（262+ passed）
- [ ] カバレッジが 74%以上を維持
- [ ] mine-py での実際の動作確認が完了
- [ ] ドキュメントが完成している

## 備考

- repom への依存は最小限に
- 既存の arq 統合（オンデマンドジョブキュー）との互換性を維持
- 段階的に実装し、各 Phase で動作確認を行う
- mine-py での実際のユースケースを考慮した設計
