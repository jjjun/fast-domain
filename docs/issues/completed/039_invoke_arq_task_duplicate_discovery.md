# Issue #039: Invoke 一覧で Arq worker タスクが二重表示される

## ステータス
- **作成日**: 2026-03-27
- **完了日**: 2026-03-28
- **優先度**: 中
- **複雑度**: 低
- **状態**: Completed

## 問題説明
`poetry run invoke -l` を実行すると、Arq worker タスクが次の 2 系統で重複表示されていました。

- `worker-start`, `worker-start-no-cron`
- `tasks.worker-start`, `tasks.worker-start-no-cron`

本来は namespaced task として 1 系統のみ表示されるべきです。

## 調査結果
- [src/fast_domain/arq/tasks/__init__.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/arq/tasks/__init__.py) が `worker_start` / `worker_start_no_cron` を package root で再 export していた
- [src/fast_domain/arq/tasks/tasks.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/arq/tasks/tasks.py) にも同じ task 実体が存在していた
- [src/fast_domain/invoke/loader.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/invoke/loader.py) は task package 配下の module を走査して `Task` を収集するため、package root と submodule の両方から同じ task を拾っていた
- assets/auth の task package は再 export せず、submodule import のみで重複を回避していた

## 対応内容
1. [src/fast_domain/arq/tasks/__init__.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/arq/tasks/__init__.py) から task の再 export を削除
2. package root は submodule import のみを行う構成に変更
3. [tests/unit_tests/tasks/test_arq_tasks.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/unit_tests/tasks/test_arq_tasks.py) の import を `fast_domain.arq.tasks.tasks` に更新
4. [tests/unit_tests/invoke/test_loader.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/unit_tests/invoke/test_loader.py) に「`tasks.worker-start` のみ登録される」ことを確認する test を追加

## 完了基準
- `poetry run invoke -l` で Arq worker タスクが 1 系統のみ表示される
- canonical な task 名を `tasks.worker-start` / `tasks.worker-start-no-cron` に統一する
- package root の再 export がなくても既存テストが通る

## 検証
- `poetry run invoke -l`
- `poetry run pytest tests/unit_tests/tasks/test_arq_tasks.py tests/unit_tests/invoke/test_loader.py --no-cov`

## 関連ドキュメント
- [docs/issues/completed/037B_task_package_auto_registration.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/issues/completed/037B_task_package_auto_registration.md)
