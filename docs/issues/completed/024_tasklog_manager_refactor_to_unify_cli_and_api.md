# Issue #024: TaskLogManager クラスで CLI と API の TaskLog ロジックを統一

## ステータス
- **作成日**: 2026-03-10
- **完了日**: 2026-03-10
- **優先度**: 中
- **複雑度**: 中
- **状態**: 完了

## 問題説明

現状、TaskLog の作成・更新・終了処理が **2箇所に重複実装** されている：

### 現在のコード構造

```
CLI 実行パス:
  executor.py
    ├── _create_task_log(task_name) → TaskLog作成
    ├── _update_task_log_success(task_log_id, message)
    ├── _update_task_log_error(task_log_id, exception, message)
    └── _finalize_task_log(task_log_id) → is_running=False

API 実行パス:
  service.py
    ├── _create_api_task_log(task_name, settings) → TaskLog作成
    ├── _update_api_task_log_success(task_log_id, message, settings)
    ├── _update_api_task_log_error(task_log_id, exception, message, settings)
    └── _finalize_api_task_log(task_log_id)
```

**問題点：**

1. **ロジックの重複**: 同じ処理が `executor` と `service` に別々に書かれている
2. **保守性の低下**: バグ修正時に2箇所修正が必要
3. **テスト複雑度**: 同じロジックをテストするため冗長なテストコード
4. **拡張性**: TaskLog 仕様変更時に影響範囲が広い

## 期待される動作

**TaskLogManager クラス** を導入して、CLI と API から **共通インターフェース** を使用する：

```python
# src/fast_domain/invoke/manager.py
class TaskLogManager:
    def __init__(self, settings: Dict[str, bool]):
        self.settings = settings
    
    def create(self, task_name: str) -> int:
        """TaskLog を作成して ID を返す"""
        # 重複チェック、DB保存
        return task_log_id
    
    def update_success(self, task_log_id: int, message: str) -> None:
        """成功時に TaskLog を更新"""
        # enable_message_logging に従ってメッセージを保存
    
    def update_error(self, task_log_id: int, exception: Exception, message: str) -> None:
        """エラー時に TaskLog を更新"""
        # error_type, traceback を保存
    
    def finalize(self, task_log_id: int) -> None:
        """実行終了時に is_running=False に更新"""
        # クリーンアップ処理
```

### 使用例

```python
# CLI 実行（executor.py）
manager = TaskLogManager(self.settings)
task_log_id = manager.create(task_name)
try:
    # タスク実行
    manager.update_success(task_log_id, output)
except Exception as e:
    manager.update_error(task_log_id, e, output)
finally:
    manager.finalize(task_log_id)

# API 実行（service.py）
manager = TaskLogManager(tracking_settings)
task_log_id = manager.create(task_name)
try:
    # タスク実行
    manager.update_success(task_log_id, output)
except Exception as e:
    manager.update_error(task_log_id, e, output)
finally:
    manager.finalize(task_log_id)
```

## 実装計画

### Phase 1: TaskLogManager クラス抽出（このissue）

1. **新ファイル作成**: `src/fast_domain/invoke/manager.py`
   - `TaskLogManager` クラス定義
   - `_create_task_log(), _update_task_log_success(), _update_task_log_error(), _finalize_task_log()` メソッド実装
   - 既存の `executor.py` と `service.py` のヘルパー関数から移行

2. **executor.py 修正**
   - `_create_task_log()` 等を削除
   - `TaskLogManager` の使用に切り替え
   - ロジック変更なし（リファクタリングのみ）

3. **service.py 修正**
   - `_create_api_task_log()` 等を削除
   - `TaskLogManager` の使用に切り替え
   - ロジック変更なし（リファクタリングのみ）

4. **テスト**
   - `TaskLogManager` の unit tests を新規作成
   - existing tests（executor/service）は同じケースをカバーするか確認
   - 回帰テスト（全テスト成功）を確認

### Phase 2: 機能拡張（別issue）

- TaskLog の拡張フィールド対応
- カスタムロギングプラグイン対応
- など

## 受け入れ基準

- ✅ `TaskLogManager` クラスが実装される
- ✅ `executor.py` が `TaskLogManager` を使用する
- ✅ `service.py` が `TaskLogManager` を使用する
- ✅ 既存の `_create_task_log()` 等は削除される（重複排除）
- ✅ 全テスト成功（366以上のテストケース）
- ✅ ロジック変更なし（既存動作は完全に保たれる）
- ✅ カバレッジ 70% 以上を維持

## 設計アプローチ

### ポイント1: セッション管理

現状：
- `executor.py`: `_get_db_session()` で session を取得
- `service.py`: `_get_db_session()` で session を取得

統一後：
- `TaskLogManager` で session を自動で取得・管理
- 呼び出し側は session について意識しない

### ポイント2: 設定値の扱い

現状：
- `executor.py`: `self.enable_message_logging`, `self.check_duplicate` などインスタンス変数
- `service.py`: `tracking_settings` という dict を都度渡す

統一後：
- `TaskLogManager.__init__(settings: Dict[str, bool])` で初期化時に受け取る
- 以降のメソッド呼び出しは設定値をパラメータとして渡さない（内部状態で管理）

### ポイント3: エラーハンドリング

統一後も同じ例外をスロー：
- `TaskAlreadyRunningError`: 重複実行検知時
- その他の例外（DB 等）は TaskLogManager 内で適切にログ

## 関連ファイル

**新規作成：**
- `src/fast_domain/invoke/manager.py`

**修正：**
- `src/fast_domain/invoke/executor.py`
- `src/fast_domain/invoke/service.py`

**テスト新規：**
- `tests/unit_tests/invoke/test_tasklog_manager.py`

**テスト修正（予定）：**
- `tests/unit_tests/invoke/test_invoke_executor.py`（若干調整）
- `tests/unit_tests/invoke/test_invoke_service.py`（若干調整し、manager との重複テスト削除）

## 関連issue

- **Issue #021**: API 実行時に TaskLog が保存されない
  - 本issue実装前提: #021で API機能が完成した後、設計改善として本issueを実施

## 優先度・スケジュール

- **優先度**: 中（機能は完成しているため、後続スプリントでOK）
- **推定工数**: 3〜4h（実装2h + テスト・検証1〜2h）
- **推奨時期**: Issue #021 次のスプリント

## 実装上の注意

1. **セッション管理**: repom の `_db_manager.get_sync_transaction()` を使用
2. **テストシナリオ**: 既存の `test_invoke_executor.py` と `test_invoke_service.py` で同じテストケースが重複する可能性があるため、クリーンアップを検討
3. **後方互換性**: public API に破壊的変更なし（internal な helper 関数のみ変更）

