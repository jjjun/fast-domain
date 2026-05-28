# Issue: feature 配下ディレクトリ構成の棚卸しと整理方針策定

## ステータス
- **作成日**: 2026-03-29
- **完了日**: 2026-03-29
- **優先度**: 中
- **複雑度**: 中

## 問題説明
`src/fast_domain` 配下では feature ごとにディレクトリを分けている一方で、task・HTTP ルート・手動確認用コードの置き場所に揺れがありました。

主な課題:

- feature 配下の task 置き場が統一されていない
- HTTP ルートが `routes.py` / `routers.py` / `asset_routes.py` に分散している
- `asset_runtime_check.py` が root `scripts/` にあり、feature 所属が見えづらい
- `task_logs.py` が root `tasks/` にあり、`invoke` 責務と分離していた
- 新配置へ寄せた後も互換 shim が残ると、未公開段階の codebase に不要な負債が残る

## 方針
- feature の通常処理は `tasks/` に統一する
- feature の HTTP 公開群は `api/` に統一する
- 手動実行の検証コードは feature 配下の `manual_tests/` に置く
- root `src/fast_domain/tasks` は横断 task package として維持する
- `TaskLog` cleanup は `invoke` 配下へ移す
- root `src/fast_domain/scripts` は廃止する
- 互換 shim は残さず、新配置へ完全移行する

## 実施内容
1. `auth` / `info` / `invoke` / `files` / `assets` の API 実体を `api/routes.py` に集約した
2. `TaskLog` cleanup task を `src/fast_domain/invoke/tasks/task_logs.py` へ移した
3. `asset_runtime_check.py` を `src/fast_domain/assets/manual_tests/asset_runtime_check.py` へ移した
4. feature declaration / config default / entry point / guides / tests を新配置に合わせて更新した
5. 互換 shim として残っていた旧ファイルを削除した

削除した旧ファイル:

- `src/fast_domain/auth/routes.py`
- `src/fast_domain/info/routes.py`
- `src/fast_domain/invoke/routes.py`
- `src/fast_domain/files/routers.py`
- `src/fast_domain/assets/api/asset_routes.py`
- `src/fast_domain/tasks/task_logs.py`
- `src/fast_domain/scripts/__init__.py`
- `src/fast_domain/scripts/asset_runtime_check.py`

## 検証
以下を実行し、回帰がないことを確認した。

```bash
poetry run pytest tests/unit_tests/invoke/test_loader.py tests/unit_tests/tasks/test_task_log_retention.py tests/unit_tests/test_asset_runtime_check.py tests/integration_tests/invoke/test_task_log_retention_cron.py tests/integration_tests/invoke/test_invoke_routes.py tests/integration_tests/invoke/test_invoke_auth_routes.py tests/integration_tests/assets/test_asset_auth_routes.py tests/integration_tests/test_file_upload_routes.py tests/integration_tests/test_info_routes.py tests/integration_tests/test_info_auth_routes.py --no-cov
```

結果: `59 passed`

## 完了基準
- feature 配下で `tasks/` `api/` `manual_tests/` の使い分けが統一されている
- `TaskLog` cleanup が `invoke` 配下へ移っている
- root `scripts/` が廃止されている
- 旧 API / 旧 task / 旧 script への互換 shim が削除されている
- guides / tests / entry point / feature declaration が新配置と整合している

## 関連ドキュメント
- [docs/guides/README.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/README.md)
- [docs/guides/feature/README.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/feature/README.md)
- [docs/guides/feature/feature_declaration_guide.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/feature/feature_declaration_guide.md)
- [docs/guides/invoke/README.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/invoke/README.md)
- [docs/issues/completed/033_standalone_runtime_check_and_sqlite_bootstrap.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/issues/completed/033_standalone_runtime_check_and_sqlite_bootstrap.md)
- [docs/issues/completed/036_runtime_info_foundation.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/issues/completed/036_runtime_info_foundation.md)
- [docs/issues/completed/038_auth_create_admin_task_relocation.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/issues/completed/038_auth_create_admin_task_relocation.md)
