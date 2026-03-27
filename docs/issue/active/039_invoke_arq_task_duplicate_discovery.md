# Issue #039: Invoke 一覧で Arq worker タスクが二重表示される

## ステータス
- **作成日**: 2026-03-27
- **優先度**: 中
- **複雑度**: 低
- **状態**: Active

## 問題説明
`poetry run invoke -l` を実行すると、Arq worker 起動タスクが次の 2 系統で重複表示される。

- `worker-start`, `worker-start-no-cron`
- `tasks.worker-start`, `tasks.worker-start-no-cron`

利用者視点では同じ意味のタスクが 2 回見えるため、正準の呼び出し方が分かりにくい。

## 調査結果
- 2026-03-27 時点の `poetry run invoke -l` で重複を再現済み
- ローダーのログでは次の 2 つのモジュールから同じタスクを読んでいる
  - `fast_domain.arq.tasks.tasks`
  - `fast_domain.arq.tasks`
- [src/fast_domain/arq/tasks/__init__.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/arq/tasks/__init__.py) が `worker_start`, `worker_start_no_cron` を再 export している
- [src/fast_domain/invoke/loader.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/invoke/loader.py) は package 配下の `sys.modules` を広く走査し、package root と submodule の両方から `Task` を収集する
- その結果、package root の top-level task と `tasks.py` 側の namespace task が同時に collection へ追加されている

## 期待される動作
- Arq worker 起動タスクは 1 系統だけ表示される
- package root と submodule の両方を import しても、同一 task が重複登録されない
- 呼び出し名の正準方針が明確になる

## 原因候補
1. `fast_domain.arq.tasks.__init__` が task を再 export している
2. loader 側に「同一 Task オブジェクト」または「同名 task」の重複排除がない

## 実装計画
1. Arq task package の export 方針を明確化する
2. package root での再 export をやめるか、loader 側で重複排除する
3. `poetry run invoke -l` で表示結果を確認する
4. 必要なら task package 設計のガイドまたはテストを更新する

## 完了基準
- `poetry run invoke -l` で Arq worker タスクが一度だけ表示される
- package discovery の方針と実装が一致している
- 今後同種の重複を防ぐためのテストまたはルールがある

## 関連ドキュメント
- [src/fast_domain/invoke/loader.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/invoke/loader.py)
- [src/fast_domain/arq/tasks/__init__.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/arq/tasks/__init__.py)
- [src/fast_domain/arq/tasks/tasks.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/arq/tasks/tasks.py)
- [docs/issue/completed/037B_task_package_auto_registration.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/issue/completed/037B_task_package_auto_registration.md)

