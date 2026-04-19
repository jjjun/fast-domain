# Issue #019: invoke タスク単位で TaskLog 保存 on/off を制御できるようにする

## ステータス
- **作成日**: 2026-03-06
- **完了日**: 2026-03-06
- **優先度**: 高
- **複雑度**: 中
- **状態**: ✅ 実装完了

## 背景
現状の `TrackedExecutor` は、invoke 実行時に対象タスクを一律で TaskLog に保存する。
そのため、情報表示系タスク（例: `repom.info`, `dev.fast-domain-info`, `dev.list-models`）でも
DB 接続が必須になり、PostgreSQL 停止時の運用性が低下する。

Issue #016（PostgreSQL 未起動時の info タスク停止）と関連するが、
本Issueは「タスク単位で保存可否を制御する機能追加」を目的とする。

## 問題説明
- `config.tasks.enable_tracking` は全体ON/OFFのみで、タスク単位制御ができない。
- `@task(track=False)` のような書き方は invoke 標準では未対応。
  - invoke 標準の `Task.__init__` に `track` 引数がなく、`TypeError` になる。
  - **ただし、invoke の task デコレータを拡張することで実現可能**。
- `invoke.yaml` で `TrackedExecutor` が固定されているため、全体OFF回避がしにくい。

## 期待される動作
- タスク定義ごとに「TaskLog保存する/しない」を選択できる。
- デフォルトでは DB に追跡記録しない（ユーザーが明示的に `track=True` を指定する場合のみ記録）。
- 追跡対象タスクは既存挙動を維持（重複実行チェック、ログ保存、エラー記録）。

## 調査結果（現状実装）
1. `TrackedExecutor.execute()` で `calls` を走査し、すべてのタスクで `_create_task_log()` を実行。
2. `_create_task_log()` は `DatabaseManager().get_sync_transaction()` により DB 接続を前提とする。
3. loader 側は `Task` オブジェクトをそのまま `Collection` へ追加しており、
   Task オブジェクトへの独自属性は保持できる。

## 実装方針（確定）

### 1. **カスタム @task デコレータの作成**
invoke の `task` デコレータをラップして拡張：

```python
# src/fast_domain/invoke/decorators.py (新規)
from invoke import task as _invoke_task

def task(
    func=None,
    *,
    track=False,  # デフォルト: DB に追跡記録しない
    **invoke_kwargs
):
    """
    fast-domain カスタム task デコレータ
    - track=False（デフォルト）: DB に記録しない（DB接続不要）
    - track=True: DB に記録する（TaskLog を作成・更新）
    """
    def decorator(func):
        task_obj = _invoke_task(**invoke_kwargs)(func)
        task_obj.should_track = track  # DB 追跡する場合のみ True
        return task_obj
    
    if func is not None:
        return decorator(func)
    else:
        return decorator
```

**使用方法:**
```python
# src/fast_domain/tasks/repom/__init__.py
from fast_domain.invoke import task

@task  # デフォルト: track=False（DB記録なし）
def info(c):
    """repom 設定情報を表示（DB接続不要）"""
    pass

@task(track=True)  # ✅ DB 操作なので記録
def migrate(c):
    """データベースマイグレーションを実行"""
    pass
```

### 2. **`fast_domain.invoke.__init__.py` を更新**
`decorators.py` から `task` をエクスポート：
```python
from .decorators import task

__all__ = ["task"]
```

### 3. **`TrackedExecutor.execute()` を修正**
`call.task.should_track` 属性をチェックして DB 操作を実行：
```python
def execute(self, *tasks):
    calls = self.normalize(tasks)
    
    # should_track=True のタスクのみ DBログを作成
    task_log_ids = {}
    for call in calls:
        should_track = getattr(call.task, 'should_track', False)
        
        if should_track:
            task_log_id = self._create_task_log(call.task.name)
            task_log_ids[call.task.name] = task_log_id
    
    # ... タスク実行・ログ更新 ...
```

### 4. **タスクファイルの更新**
- インポート切り替え: `from invoke import task` → `from fast_domain.invoke import task`
- DB 操作タスク: `@task(track=True)` に明示的マーク
  - `repom.migrate`, `repom.rollback`, `repom.reset`, `repom.alembic_setup`
  - `repom.reset_migration`, `repom.backup`, `repom.restore`, `repom.master_data_sync`
- 情報表示タスク: `@task` （デフォルト track=False）
  - `repom.info`, `dev.list_models`, `dev.fast_domain_info`
  - `clean.pycache`, `clean.pytest_cache`, `clean.coverage`, `clean.all`

### 5. **ドキュメント追加**
- `docs/guides/invoke/tracked_task.md` - タスク単位制御の使い方
- `docs/guides/invoke/configuration.md` - 制御仕様

### 6. **テスト追加**
- `track=False` （デフォルト）タスクが DB 非接続で実行されること
- `track=True` タスクで従来通り TaskLog が作成されること
- パラメータ統合テスト

## 完了基準
1. ✅ カスタム `@task(track=False/True)` デコレータが実装されている
2. ✅ `track` パラメータでタスク単位の DB 追跡制御ができる
3. ✅ デフォルト（track=False）で DB に接続しない
4. ✅ タスク属性 `should_track` が正しく設定される
5. ✅ Executor が `should_track` をチェックして DB 操作をスキップ
6. ✅ すべてのタスクファイルが新デコレータに対応
7. ✅ テストで正常動作を検証
8. ✅ ドキュメント化

## デメリット・注意事項

### デフォルト動作の変更
- **変更前**: タスクをデコレータで明示しない → TaskLog を保存
- **変更後**: タスクをデコレータで明示しない → TaskLog を保存**しない**
- **影響**: DB 操作タスクは `@task(track=True)` の明示が必須になる

### invoke 標準との差異
- fast-domain が独自の `@task` デコレータを提供
- 新規開発者が混乱する可能性 → **ドキュメント化で対応**

### IDE 補完
- IDE が `track` パラメータの補完を完全に認識しない可能性
- **解決方法**: type hint と docstring で対応

## 関連ファイル

### 新規作成
- `src/fast_domain/invoke/decorators.py` - カスタムデコレータ実装

### 既存ファイル修正
- `src/fast_domain/invoke/__init__.py` - decorators.py から task をエクスポート
- `src/fast_domain/invoke/executor.py` - should_track 属性チェック処理追加
- `src/fast_domain/tasks/repom/__init__.py` - track パラメータ適用
- `src/fast_domain/tasks/repom/postgres.py` - インポート切り替え
- `src/fast_domain/tasks/repom/redis.py` - インポート切り替え
- `src/fast_domain/tasks/dev.py` - track パラメータ適用
- `src/fast_domain/tasks/clean.py` - インポート切り替え

### テスト
- `tests/unit_tests/invoke/test_task_decorator.py` - デコレータテスト
- `tests/integration_tests/invoke/test_task_tracking.py` - 実装テスト

