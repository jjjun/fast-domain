# Issue #040: assets 関連 Invoke タスクが task discovery に載らない

## ステータス
- **作成日**: 2026-03-27
- **完了日**: 2026-03-28
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed

## 問題説明
[src/fast_domain/assets/tasks/assets.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/assets/tasks/assets.py)
には `purge_assets`, `restore_assets`, `verify_assets` が実装されているが、
`poetry run invoke -l` の一覧には表示されていなかった。

assets task package 自体は存在していたため、原因は task 実装不足ではなく、
assets feature の enable 方針と runtime discovery の不一致にあった。

## 調査結果
- `AssetConfig` では `assets.enable = False`
- `assets.task_packages = "fast_domain.assets.tasks"` は定義済み
- assets は [feature_registry.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/feature_registry.py)
  で `enabled_attr="assets.enable"` を持つ dynamic feature として管理されている
- そのため `FastDomainConfig.get_task_packages()` は `assets.enable=True` のときだけ
  `fast_domain.assets.tasks` を discovery 対象へ追加する
- 2026-03-28 時点の通常 runtime では `hook_config()` が assets を有効化しておらず、
  `config.get_task_packages()` に assets task package が入っていなかった
- 一方で `hook_config_runtime_check()` では `config.assets.enable = True` が設定されており、
  runtime 間で挙動がずれていた

## 対応内容
1. [src/fast_domain/assets/config.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/assets/config.py)
   の `AssetConfig.enable` は default `False` のまま維持
2. [src/fast_domain/config_hook.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/config_hook.py)
   の通常 `hook_config()` で `config.assets.enable = True` を設定
3. [tests/unit_tests/test_config.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/unit_tests/test_config.py)
   を更新し、assets は default disabled だが明示 enable 時に router / task / model へ載ることを確認
4. [tests/unit_tests/invoke/test_loader.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/unit_tests/invoke/test_loader.py)
   を更新し、fast-domain runtime では assets task package が含まれ、
   `assets.purge-assets`, `assets.restore-assets`, `assets.verify-assets` が登録されることを固定
5. [tests/unit_tests/test_routes.py](/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/unit_tests/test_routes.py)
   を整理し、router discovery の unit test が assets auto-enable の影響を受けないよう isolation を明示
6. assets ガイドを更新し、「default disabled / fast-domain runtime では hook で enabled」の説明へ統一

## 完了基準
- `poetry run invoke -l` に assets task が表示される
- `assets.purge-assets`, `assets.restore-assets`, `assets.verify-assets` の 3 つが namespaced task として確認できる
- assets が default disabled であることが code / test / docs で一致する
- `fast-domain` の通常 runtime では `hook_config()` により assets task が discovery に載る

## 検証
- `poetry run invoke -l`
- `poetry run pytest tests/unit_tests/test_config.py tests/unit_tests/invoke/test_loader.py tests/unit_tests/assets/test_asset_tasks.py tests/unit_tests/test_config_hook_standalone.py --no-cov`
- `poetry run pytest tests/unit_tests/test_routes.py --no-cov`

## 関連ドキュメント
- [docs/guides/assets/configuration.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/assets/configuration.md)
- [docs/guides/assets/usage.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/assets/usage.md)
- [docs/guides/config_hook.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/config_hook.md)
