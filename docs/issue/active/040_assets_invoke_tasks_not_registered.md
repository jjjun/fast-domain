# Issue #040: assets 関連 Invoke タスクが task discovery に載らない

## ステータス
- **作成日**: 2026-03-27
- **優先度**: 中
- **複雑度**: 中
- **状態**: Active

## 問題説明
`src/fast_domain/assets/tasks/assets.py` には `purge_assets`, `restore_assets`, `verify_assets` が定義されているが、`poetry run invoke -l` の一覧には表示されない。

assets 機能は generic asset feature として実装済みであり、task package も存在するため、invoke 一覧に出ないのは feature 設定か task discovery のどちらかが期待とズレている。

## 調査結果
- 2026-03-27 時点の `poetry run invoke -l` には assets 系 task が表示されない
- ランタイム設定確認では以下だった
  - `config.assets.enable = False`
  - `config.assets.task_packages = "fast_domain.assets.tasks"`
  - `config.get_task_packages() = ['fast_domain.tasks', 'fast_domain.arq.tasks', 'fast_domain.info.tasks']`
- [src/fast_domain/feature_registry.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/feature_registry.py) では assets は dynamic feature declaration で、`assets.enable` が True のときだけ `assets.task_packages` が採用される
- [src/fast_domain/assets/config.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/assets/config.py) 自体には `task_packages = "fast_domain.assets.tasks"` が定義されている
- [src/fast_domain/config_hook.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/config_hook.py) の通常 `hook_config()` では `config.assets.enable = True` が設定されていない
- そのため task package 定義は存在しているが、feature が無効のままなので discovery 対象に入っていない

## 期待される動作
- fast-domain 自身で assets 機能を利用する前提なら、assets task が invoke 一覧に出る
- 逆に feature を無効にする設計なら、一覧に出ない理由と有効化手順が明確である
- assets feature の enable 方針と task package discovery の整合が取れている

## 原因候補
1. assets feature を enable する設計判断が通常 runtime に反映されていない
2. assets task package は定義済みだが、`assets.enable` 条件により自動登録から外れている
3. assets を generic feature として常時見せるのか、consumer opt-in にするのかの方針が未整理

## 実装計画
1. fast-domain における assets feature の既定 enable 方針を確認する
2. `config_hook` / feature declaration / task discovery の責務を揃える
3. 必要なら `assets.enable` の既定値または hook 設定を見直す
4. invoke 一覧とドキュメントを確認する

## 完了基準
- assets task が一覧に出るべきかどうかの方針が明文化されている
- 方針に沿って `poetry run invoke -l` の結果が期待通りになる
- assets feature の enable 条件と task discovery 条件が一致している

## 関連ドキュメント
- [docs/guides/assets/README.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/assets/README.md)
- [docs/guides/config_hook.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/config_hook.md)
- [docs/guides/feature/feature_declaration_guide.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/feature/feature_declaration_guide.md)
- [src/fast_domain/feature_registry.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/feature_registry.py)
- [src/fast_domain/config_hook.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/config_hook.py)
- [src/fast_domain/assets/tasks/assets.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/assets/tasks/assets.py)

