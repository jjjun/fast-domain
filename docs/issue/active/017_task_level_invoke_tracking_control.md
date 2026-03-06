# Issue #017: invoke タスク単位で TaskLog 保存 on/off を制御できるようにする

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
- `@task(log=False)` のような書き方は invoke 標準では未対応。
  - invoke 標準の `Task.__init__` に `log` 引数がなく、`TypeError` になる。
  - **ただし、invoke の task デコレータを拡張することで実現可能**。
- `invoke.yaml` で `TrackedExecutor` が固定されているため、全体OFF回避がしにくい。

## 期待される動作
- タスク定義ごとに「TaskLog保存する/しない」を選択できる。
- 非保存タスクは DB に接続せず実行できる（TaskLog作成・更新・finalizeをスキップ）。
- 保存対象タスクの既存挙動（重複実行チェック、ログ保存、エラー記録）は維持される。

## 調査結果（現状実装）
1. `TrackedExecutor.execute()` で `calls` を走査し、すべてのタスクで `_create_task_log()` を実行。
2. `_create_task_log()` は `DatabaseManager().get_sync_transaction()` により DB 接続を前提とする。
3. loader 側は `Task` オブジェクトをそのまま `Collection` へ追加しており、
   Task オブジェクトへの独自属性は保持できる。

## 実装方針（確定）

### 1. **カスタム @task デコレータの作成（推奨）**
invoke の `task` デコレータをラップして拡張：

```python
# src/fast_domain/invoke/decorators.py (新規)
from invoke import task as _invoke_task

def task(log=True, **invoke_kwargs):
    """
    fast-domain カスタム task デコレータ
    - log=False で TaskLog を作成しない
    - log=True（デフォルト）で従来通り TaskLog を保存
    
    Args:
        log (bool): TaskLog への保存を行うか（デフォルト: True）
        **invoke_kwargs: invoke.task の標準パラメータを全て対応
    """
    def decorator(func):
        task_obj = _invoke_task(**invoke_kwargs)(func)
        task_obj.skip_tracking = (not log)  # log=False なら skip_tracking=True
        return task_obj
    return decorator
```

**使用方法:**
```python
# src/fast_domain/tasks/repom/__init__.py
from fast_domain.invoke import task

@task(log=False)  # ✅ DB接続せず実行
def info(c):
    """情報表示のみ、TaskLog保存しない"""
    pass

@task  # デフォルト: log=True
def setup(c):
    """セットアップ実行、TaskLog保存"""
    pass
```

### 2. **`fast_domain.invoke.__init__.py` を更新**
`decorators.py` から `task` をエクスポート：
```python
from .decorators import task

__all__ = ["task"]
```

### 3. **`TrackedExecutor.execute()` を修正**
`call.task.skip_tracking` 属性をチェックして DB 操作をスキップ：
```python
def execute(self, *args, **kwargs):
    # ...
    for call in calls:
        if not getattr(call.task, 'skip_tracking', False):
            task_log_id = self._create_task_log(call)
        # ... task 実行 ...
        if not getattr(call.task, 'skip_tracking', False):
            self._update_task_log_success(task_log_id)
```

### 4. **タスクファイルのインポート切り替え**
- `from invoke import task` → `from fast_domain.invoke import task`
- 対象ファイル:
  - `src/fast_domain/tasks/dev.py`
  - `src/fast_domain/tasks/repom/__init__.py`
  - `src/fast_domain/tasks/repom/postgres.py`
  - `src/fast_domain/tasks/repom/redis.py`
  - `src/fast_domain/tasks/clean.py`

### 5. **ドキュメント追加**
- `docs/guides/invoke/tracked_task.md` - タスク単位制御の使い方
- `docs/guides/invoke/configuration.md` - 制御仕様と優先順位

### 6. **テスト追加**
- `log=False` タスクが DB 非接続で実行されること
- `log=True` または未指定タスクで従来通り TaskLog が作成されること
- 複数タスク混在時の正常動作確認

## 完了基準
1. カスタム `@task(log=False)` デコレータが実装されている
2. タスクファイルが新デコレータに切り替わっている
3. `log=False` タスク実行時に TaskLog が作成されないことをテストで保証
4. `log=True` または未指定タスクで従来通り TaskLog が作成されることを検証
5. 複数タスク同時実行時に保存対象/非対象が混在しても正しく動作する
6. 使用例がドキュメント化されている
7. 既存 TaskLog 機能（重複チェック、メッセージ記録、エラー記録）に回帰がない

## デメリット・注意事項

### 1. **invoke 標準との差異**
- fast-domain が独自の `@task` デコレータを提供するため、invoke 標準ドキュメントとの乖離が生じる
- 新規開発者が混乱する可能性 → **十分なドキュメント化で対応**

### 2. **IDE 補完の潜在的問題**
- IDE が `fast_domain.invoke.task` の補完を完全に認識しない可能性
- invoke 標準の補完は効くが、カスタム引数（`log`）の補完は不確定
- **解決方法**: type hint を明確に記載、docstring を充実させる

### 3. **invoke 新バージョン対応の手間**
- invoke が新しいバージョンで標準デコレータに新しい引数を追加した場合、手動対応が必要
- **キャッチ**: `**invoke_kwargs` で全引数を forward しているため、多くのケースで自動対応可能
- **例外**: 複数の同名パラメータが存在する場合など

### 4. **既存タスクの migration**
- すべての `from invoke import task` を `from fast_domain.invoke import task` に変更
- 一度だけの作業だが、既存タスクが多い場合は手間
- **対象**: `src/fast_domain/tasks/` 配下の全タスクファイル

### 5. **invoke 標準互換性の維持**
- fast-domain の `@task` が invoke の標準 `@task` と 100% 互換であることを保証する必要
- 将来的なデコレータパラメータ拡張（例: `@task(log=False, dry_run=True)`）を想定した設計が必須

## 関連ファイル

### 新規作成
- `src/fast_domain/invoke/decorators.py` - カスタムデコレータ実装

### 既存ファイル修正
- `src/fast_domain/invoke/__init__.py` - decorators.py から task をエクスポート
- `src/fast_domain/invoke/executor.py` - skip_tracking 属性チェック処理追加
- `src/fast_domain/tasks/dev.py` - インポート切り替え
- `src/fast_domain/tasks/repom/__init__.py` - インポート切り替え + log=False 適用
- `src/fast_domain/tasks/repom/postgres.py` - インポート切り替え
- `src/fast_domain/tasks/repom/redis.py` - インポート切り替え
- `src/fast_domain/tasks/clean.py` - インポート切り替え

### ドキュメント作成
- `docs/guides/invoke/tracked_task.md` - タスク単位制御の使い方
- `docs/guides/invoke/configuration.md` - 制御仕様と優先順位

### テスト
- `tests/unit_tests/invoke/` - デコレータテスト
- `tests/integration_tests/invoke/` - executor 統合テスト
