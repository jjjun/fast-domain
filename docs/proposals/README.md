# Proposals Directory

`docs/proposals/` は、fast-domain から他 package / downstream project /
関連 repository へ共有する修正提案、移行メモ、仕様調整案を置く場所です。

proposal は実装済み仕様ではありません。現行仕様の判断は常に
`docs/guides/` を優先してください。

## 使う場面

- fast-domain だけでは完結せず、downstream project 側の変更や判断が必要。
- `repom` / `mine-py` / 関連 package との仕様調整が必要。
- 影響範囲、migration order、target project 側の確認事項を共有したい。
- issue にすると fast-domain 内部実装タスクに見えすぎる。

## issue / guides / proposals の違い

### `docs/issues/`

- fast-domain repository 内で実装または修正する具体タスク。
- 作業追跡、完了基準、実装計画を持つ。

### `docs/guides/`

- 現行仕様、推奨運用、実装上の判断基準。
- downstream project や AI agent が参照する実用ガイド。

### `docs/proposals/`

- 他 package / 他 repo / 関連 project に向けた提案。
- まだ相手側の合意や実装が完了していない論点を共有可能な Markdown として残す。

## ファイル命名

proposal 本文は次の形式にします。

```text
NNN_<target>_<slug>.md
```

- `NNN`: 3 桁連番。`README.md` と `_template.md` を除いた最大番号 + 1。
- `target`: 対象 package / project の識別子。
- `slug`: テーマを表す snake_case。

例:

- `002_mine_py_migrate_decorators_to_endpoints.md`
- `009_repom_logging_active_daily_file_handler.md`
- `015_repom_dependency_update_notes.md`

## ステータス

proposal の metadata table では次の値を目安にします。

- `draft`: 作成中。まだ共有前。
- `proposed`: 提案として共有済み。
- `accepted`: 方針合意済み。
- `implemented`: target package または関係先で反映済み。
- `rejected`: 採用しない判断。
- `withdrawn`: 提案を取り下げ。

## 書き方

- `Current state` と `Proposed change` を分ける。
- fast-domain 側でやること、target project 側でやることを明確にする。
- migration / rollout order と verification scope を書く。
- 関連ファイルは fast-domain 側と target 側の両方を入れる。
- proposal が fast-domain 内部タスクに変わった場合は `docs/issues/active/`
  に切り出す。

## Current Proposals

- [001_fast_domain_thumbnail_sync_status_enum_persistence.md](./001_fast_domain_thumbnail_sync_status_enum_persistence.md)
- [002_mine_py_migrate_decorators_to_endpoints.md](./002_mine_py_migrate_decorators_to_endpoints.md)
- [003_mine_py_link_asset_site_check_and_screenshot.md](./003_mine_py_link_asset_site_check_and_screenshot.md)
- [004_repom_autodatetime_timezone_aware.md](./004_repom_autodatetime_timezone_aware.md)
- [005_mine_py_apply_invoke_arq_job_timeout_metadata.md](./005_mine_py_apply_invoke_arq_job_timeout_metadata.md)
- [006_mine_py_apply_asset_failed_retry_policy.md](./006_mine_py_apply_asset_failed_retry_policy.md)
- [007_mine_py_apply_video_asset_verification_e2e.md](./007_mine_py_apply_video_asset_verification_e2e.md)
- [008_client_gui_youtube_download_delete.md](./008_client_gui_youtube_download_delete.md)
- [009_repom_logging_active_daily_file_handler.md](./009_repom_logging_active_daily_file_handler.md)
- [010_mine_py_apply_auth_jwt_contract.md](./010_mine_py_apply_auth_jwt_contract.md)
- [011_mine_py_apply_auth_jwt_ops_tasks.md](./011_mine_py_apply_auth_jwt_ops_tasks.md)
- [012_mine_py_update_auth_router_import.md](./012_mine_py_update_auth_router_import.md)
- [013_mine_py_apply_auth_runtime_refactor.md](./013_mine_py_apply_auth_runtime_refactor.md)
- [014_mine_py_dependency_update_notes.md](./014_mine_py_dependency_update_notes.md)
- [015_repom_dependency_update_notes.md](./015_repom_dependency_update_notes.md)
- [016_fast_domain_consumers_dependency_refresh_notice.md](./016_fast_domain_consumers_dependency_refresh_notice.md)
- [017_repom_test_suite_hygiene_after_dependency_refresh.md](./017_repom_test_suite_hygiene_after_dependency_refresh.md)
- [018_mine_js_apply_auth_token_expiration_contract.md](./018_mine_js_apply_auth_token_expiration_contract.md)
- [019_mine_py_apply_auth_login_rate_limit_contract.md](./019_mine_py_apply_auth_login_rate_limit_contract.md)
- [020_mine_js_apply_auth_login_rate_limit_contract.md](./020_mine_js_apply_auth_login_rate_limit_contract.md)

- [021_mine_py_adopt_config_hooks_helpers.md](./021_mine_py_adopt_config_hooks_helpers.md)
- [022_repom_remove_unused_imports_in_config_hook.md](./022_repom_remove_unused_imports_in_config_hook.md)
- [023_mine_py_apply_fast_domain_invoke_arq_safety_fix.md](./023_mine_py_apply_fast_domain_invoke_arq_safety_fix.md)
- [024_mine_py_apply_asset_create_or_get_helpers.md](./024_mine_py_apply_asset_create_or_get_helpers.md)
- [025_mine_py_arq_redis_settings_via_repom_config.md](./025_mine_py_arq_redis_settings_via_repom_config.md)
- [026_mine_py_adopt_fast_domain_public_helpers.md](./026_mine_py_adopt_fast_domain_public_helpers.md)
- [027_repom_adopt_basekit_shared_infra.md](./027_repom_adopt_basekit_shared_infra.md)
- [028_mine_py_migrate_shared_infra_to_basekit.md](./028_mine_py_migrate_shared_infra_to_basekit.md)
- [029_repom_remove_config_hook_compat_layer.md](./029_repom_remove_config_hook_compat_layer.md)
- [030_mine_py_fix_basekit_migration_runtime_imports.md](./030_mine_py_fix_basekit_migration_runtime_imports.md)
- [031_mine_py_adopt_fast_domain_basekit_discovery.md](./031_mine_py_adopt_fast_domain_basekit_discovery.md)
- [032_mine_py_repom_basekit_main_branch_updates.md](./032_mine_py_repom_basekit_main_branch_updates.md)
- [033_mine_py_apply_fast_domain_compat_cleanup.md](./033_mine_py_apply_fast_domain_compat_cleanup.md)
- [034_repom_introduce_config_hooks_env_apply_helpers.md](./034_repom_introduce_config_hooks_env_apply_helpers.md)
- [035_mine_py_apply_repom_redis_env_helper.md](./035_mine_py_apply_repom_redis_env_helper.md)
- [036_fast_domain_safe_invoke_tee_encoding.md](./036_fast_domain_safe_invoke_tee_encoding.md)
- [037_mine_py_adopt_docker_autostart_env_overrides.md](./037_mine_py_adopt_docker_autostart_env_overrides.md)
- [038_mine_py_frontend_youtube_delete_retry_contract.md](./038_mine_py_frontend_youtube_delete_retry_contract.md)

---

最終更新: 2026-05-17
