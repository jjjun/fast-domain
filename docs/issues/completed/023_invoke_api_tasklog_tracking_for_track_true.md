# Issue #023: API 実行時に TaskLog が保存されない（監査・重複チェック不可）

## ステータス
- **作成日**: 2026-03-10
- **優先度**: 高
- **複雑度**: 中
- **状態**: 実装完了

## 問題説明

現状、`POST /tasks/{task_name}/run` 経由でタスクを実行しても、`task_logs` テーブルに実行ログが保存されない。

調査で以下を確認済み:

- `execute_invoke_task()` の `should_track=True` 分岐に DB 保存処理が実装されていない
- `task_log_id` は常に `None` のまま返る
- 実行時に `TaskLog tracking not fully implemented for API execution yet` の warning が出る
- ドキュメントにも API 実行時の TaskLog 記録が未完成と記載されている

## 根本的な問題

API 経由実行で TaskLog が保存されないと：

1. **監査の欠落**: API 実行履歴が追跡できない
2. **重複チェック不可**: 同時実行を検知・防止できない
3. **セキュリティリスク**: 外部公開エンドポイントなのに実行記録がない
4. **トレーサビリティの低下**: 障害調査時に実行履歴が見えない

## 期待される動作

**API 経由実行は `api_enabled=True` なら常に TaskLog を作成する**

設計方針：
- `track` 属性は CLI 実行時のみに影響する
- API は外部公開エンドポイントなので監査とセキュリティの観点から**常に記録**
- 重複実行チェックは API でも必須

具体的な動作：
- 成功時:
  - `task_logs` にレコードが作成される
  - `is_running=False` で終了する
  - 設定に

### 1. API 実行時の TaskLog ライフサイクル実装

`execute_invoke_task()` を修正：
```python
# API 経由は常に TaskLog を作成（api_enabled=True なら無条件）
# track 属性は無視（CLI のみに影響）
should_track = True

if should_track:
    task_log_id = _create_api_task_log(task_name, tracking_settings)
```

### 2. 重複実行チェック

`_create_api_task_log()` で重複チェックを実装：
- 同じタスクの直近ログが `is_running=True` かつプロセス生存中なら例外
- `config.tasks.check_duplicate` 設定に従う
- `psutil` 利用可否と `block_without_psutil` 設定を考慮

### 3. 設定の扱い

| 設定 | CLI 実行 | API 実行 |
|------|---------|----------|
| `track=True` | 記録する | 記録する（常に） |
| `track=False` | 記録しない | **記録する**（API は常に） |
| `enable_message_logging` | 適用 | 適用 |
| `check_duplicate` | 適用 | 適用 |
| `block_without_psutil` | 適用 | 適用 |

### 4. テスト追加・更新

- Unit: API 実行の成功/失敗/重複チェックケース
- Integration: API 経由実行後の `task_logs` 検証
- 既存テストの期待値を更新

### 5. ドキュメント更新

- `docs/guides/invoke/api.md`: API は常に記録することを明記
- [ ] API 経由実行は `track` 属性に関係なく **常に** `task_logs` に保存される
- [ ] 成功・失敗どちらでも `is_running` が最終的に `False` になる
- [ ] レスポンス `task_log_id` が適切に返る
- [ ] 重複実行時に `TaskAlreadyRunningError` または HTTP 409 が返る
- [ ] 関連 unit/integration テストが成功する
- [ ] invoke ガイドの説明が実装と一致する
- [ ] CLI と API の動作の違いがドキュメント化されている/tracked_task.md`

## すり合わせポイント

- A. API 実行時に重複実行チェック（`check_duplicate`）を CLI と同様に適用するか
- B. API 実行時の stdout/stderr を `TaskLog.message` に保存するか（`enable_message_logging` 準拠）
- C. 失敗時 traceback の保存粒度（全文保存か、要約保存か）

## 完了基準 ✅

- ✅ `track=True` かつ API 実行で `task_logs` に保存される
- ✅ `track=False` でも API 実行時は `task_logs` に保存される（新設計）
- ✅ `enable_tracking=False` で全グローバル記録が機能停止
- ✅ 成功・失敗どちらでも `is_running` が最終的に `False`
- ✅ レスポンス `task_log_id` が適切に返る
- ✅ 重複実行チェック（`check_duplicate`）が API でも動作
- ✅ 関連 unit/integration テストが成功（367 passed）
- ✅ invoke ガイドの説明が実装と一致
- ✅ CLI と API の動作の違いがドキュメント化

## 関連ファイル

- `src/fast_domain/invoke/service.py`
- `src/fast_domain/invoke/repository.py`
- `src/fast_domain/invoke/executor.py`
- `tests/unit_tests/invoke/test_invoke_service.py`
- `tests/integration_tests/invoke/test_invoke_routes.py`
- `docs/guides/invoke/api.md`
- `docs/guides/invoke/README.md`
- `docs/guides/invoke/tracked_task.md`

