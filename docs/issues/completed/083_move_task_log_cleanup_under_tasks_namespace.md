# Issue: move TaskLog cleanup under tasks namespace

## ステータス

- **作成日**: 2026-04-23
- **優先度**: 中
- **複雑度**: 中
- **完了日**: 2026-04-23

## 問題説明

TaskLog retention cleanup は現在 `fast_domain.invoke.tasks.task_logs` に定義されており、Invoke task discovery 上は `task-logs.cleanup-task-logs` として表示される。

このタスクは TaskLog API そのものではなく、運用用の定期メンテナンスタスクであるため、`tasks.refresh-registry` や `tasks.list-cron` と同じ `tasks.*` namespace に配置した方が `poetry run invoke -l` の一覧で見つけやすい。

現行:

- `task-logs.cleanup-task-logs`

期待:

- `tasks.cleanup-task-logs`

## 現状調査

- 実装本体:
  - `src/fast_domain/invoke/tasks/task_logs.py`
  - `_cleanup_task_logs()`
  - `cleanup_task_logs`
- `fast_domain.invoke.tasks.__init__` が `task_logs.py` と `tasks.py` を import している
- task loader は module path を namespace 化するため、`task_logs.py` の task は `task-logs.*` になる
- `src/fast_domain/invoke/tasks/tasks.py` 配下に置けば `tasks.*` namespace になる
- cron metadata は `cleanup_task_logs.arq_cron == {"hour": 12, "minute": 6}`
- 既存 tests は旧名を前提にしている:
  - `tests/unit_tests/tasks/test_task_log_retention.py`
  - `tests/integration_tests/invoke/test_task_log_retention_cron.py`
  - `tests/unit_tests/invoke/test_loader.py`
- docs も旧名を前提にしている:
  - `docs/guides/invoke/configuration.md`

## 期待される動作

- `poetry run invoke -l` に `tasks.cleanup-task-logs` が表示される
- `task-logs.cleanup-task-logs` は表示されない
- cron 登録名も `tasks.cleanup-task-logs` になる
- TaskLog retention cleanup の内部挙動は変えない
- 過去互換 alias は残さない

## 実装計画

1. `src/fast_domain/invoke/tasks/task_logs.py` の helper と task を `src/fast_domain/invoke/tasks/tasks.py` へ移す
2. `fast_domain.invoke.tasks.__init__` から `task_logs.py` import を削除する
3. 必要なら空になった `task_logs.py` を削除する
4. tests の import path と期待 task 名を更新する
   - `_cleanup_task_logs`, `cleanup_task_logs` の import を `fast_domain.invoke.tasks.tasks` に変更
   - cron 登録名を `tasks.cleanup-task-logs` に変更
   - loader test の task name を変更
5. docs の TaskLog retention cleanup 記述を `tasks.cleanup-task-logs` に更新する
6. `poetry run invoke -l` で旧 namespace が消え、新 namespace が表示されることを確認する

## 完了基準

- [x] `tasks.cleanup-task-logs` が discovery / cron に登録される
- [x] `task-logs.cleanup-task-logs` が discovery / cron に残らない
- [x] TaskLog cleanup の retention / include_running 挙動が維持される
- [x] 関連 unit / integration test が通る
- [x] guide の task 名が現行実装と一致する

## 実装結果

- TaskLog cleanup helper / task を `src/fast_domain/invoke/tasks/tasks.py` へ移動した
- `src/fast_domain/invoke/tasks/task_logs.py` を削除した
- `fast_domain.invoke.tasks.__init__` から `task_logs.py` import を削除した
- cron / loader / retention tests の期待名を `tasks.cleanup-task-logs` へ更新した
- invoke configuration guide の task 名を `tasks.cleanup-task-logs` へ更新した

検証:

- `poetry run pytest tests/unit_tests/tasks/test_task_log_retention.py tests/integration_tests/invoke/test_task_log_retention_cron.py tests/unit_tests/invoke/test_loader.py tests/unit_tests/invoke/test_invoke_tasks.py tests/integration_tests/test_info_routes.py -q`
- `poetry run invoke -l`

## 関連ドキュメント

- `docs/guides/invoke/configuration.md`
- `docs/guides/invoke/README.md`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/testing/README.md`
