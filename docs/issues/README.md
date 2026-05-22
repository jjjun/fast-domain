# Issue Management

Fast Domain プロジェクトの問題管理。

## 📋 Issue ステータス

### active/ - 作業中・未着手
現在進行中または計画中のタスク。active の時点で連番を付与して管理します。

### completed/ - 完了済み
完了したタスクを active と同じ連番のまま管理します。

注意:
- `completed/` は当時の実装・判断を残す履歴です
- 現行仕様の判断は `docs/guides/` を優先してください
- 誤参照を防ぐため、明確なリンク切れや旧入口への参照のみ最小修正することがあります

## 🔄 ワークフロー

```
1. 問題発見 → active/NNN_name.md 作成
2. 実装作業
3. 完了 → completed/NNN_name.md へ移動（連番維持）
4. このREADME.mdを更新
```

補足:
- 他 package / project 向けの提案から fast-domain 内部作業が発生した場合も、実装タスクは `active/` に起票します
- 提案文書そのものは `docs/proposals/` に残し、issue から参照します

## 📝 Issue テンプレート

```markdown
# Issue: [Title]

## ステータス
- **作成日**: YYYY-MM-DD
- **優先度**: 高/中/低
- **複雑度**: 高/中/低

## 問題説明
[何が問題か]

## 期待される動作
[どうあるべきか]

## 実装計画
1. ステップ1
2. ステップ2

## 完了基準
[何が達成されれば完了か]

## 関連ドキュメント
[リンク]
```

---

## 🚧 Active Issues

- [#154: fast-domain の後方互換残存とデッドコード整理 (mine-py 単独 consumer 前提)](active/154_dependencies_backward_compat_and_dead_code.md)

## ✅ Completed Issues

- [#001: test_environment_improvements](completed/001_test_environment_improvements.md)
- [#002: crud_tests_and_factories](completed/002_crud_tests_and_factories.md)
- [#003: integrate_repom_config_with_fast_domain](completed/003_integrate_repom_config_with_fast_domain.md)
- [#004: router_discovery_error_handling](completed/004_router_discovery_error_handling.md)
- [#005: lifespan_configuration](completed/005_lifespan_configuration.md)
- [#006: update_endpoint_array_fields](completed/006_update_endpoint_array_fields.md)
- [#007: add_arq_integration](completed/007_add_arq_integration.md)
- [#008: fastapi_users_authentication](completed/008_fastapi_users_authentication.md)
- [#009: auth_integration_tests_async_sync_incompatibility](completed/009_auth_integration_tests_async_sync_incompatibility.md)
- [#010: session_lifecycle_broken_implicit_session](completed/010_session_lifecycle_broken_implicit_session.md)
- [#011: load_models_timing_issue](completed/011_load_models_timing_issue.md)
- [#012: repom_compatibility_issues](completed/012_repom_compatibility_issues.md)
- [#013: test_db_setup_in_tests](completed/013_test_db_setup_in_tests.md)
- [#014: asset_verification_runtime_design](completed/014_asset_verification_runtime_design.md)
- [#015: task_loader_multiple_directories](completed/015_task_loader_multiple_directories.md)
- [#016: arq_redis_docker_automation](completed/016_arq_redis_docker_automation.md)
- [#017: redis_port_hardcoded_values](completed/017_redis_port_hardcoded_values.md)
- [#018: invoke_info_hang_with_postgres_down](completed/018_invoke_info_hang_with_postgres_down.md)
- [#019: task_level_invoke_tracking_control](completed/019_task_level_invoke_tracking_control.md)
- [#020: postgres_database_name_mismatch](completed/020_postgres_database_name_mismatch.md)
- [#021: exec_env_conditional_db_type_not_applied](completed/021_exec_env_conditional_db_type_not_applied.md)
- [#022: invoke_api_task_exposure_control](completed/022_invoke_api_task_exposure_control.md)
- [#023: invoke_api_tasklog_tracking_for_track_true](completed/023_invoke_api_tasklog_tracking_for_track_true.md)
- [#024: tasklog_manager_refactor_to_unify_cli_and_api](completed/024_tasklog_manager_refactor_to_unify_cli_and_api.md)
- [#025: fast_domain_redis_repom_integration](completed/025_fast_domain_redis_repom_integration.md)
- [#026: integrate-authenticated-test-client](completed/026_integrate-authenticated-test-client.md)
- [#027: repom-test-db-url-configuration](completed/027_repom-test-db-url-configuration.md)
- [#028: Invoke と Arq の統合（現行実装ベース）](completed/028_invoke_arq_integration.md)
- [#029: create_invoke_task による Invoke-Arq ブリッジ](completed/029_create_invoke_task_for_arq_bridge.md)
- [#030: 依存関係の脆弱性通知確認と対応方針整理](completed/030_dependency_vulnerability_review.md)
- [#031: repom_reusable_sync_transaction_migration](completed/031_repom_reusable_sync_transaction_migration.md)
- [#032: assets と通常ファイルアップロードの保存先分離とグループ指定対応](completed/032_separate_asset_and_file_upload_locations.md)
- [#033: standalone runtime check と SQLite bootstrap の整理](completed/033_standalone_runtime_check_and_sqlite_bootstrap.md)
- [#034: startup_hooks と lifespan の責務整理](completed/034_startup_hooks_and_lifespan_policy.md)
- [#035: auth_users の公開プロフィール最小拡張](completed/035_auth_user_profile_extension.md)
- [#036: runtime info 基盤の整備](completed/036_runtime_info_foundation.md)
- [#036: task 向け sync asset ingestion service の整備](completed/036_sync_asset_ingestion_service_for_tasks.md)
- [#037-A: Router 自動登録基盤](completed/037A_router_auto_registration_completed.md)
- [#037-B: Task package 自動登録基盤](completed/037B_task_package_auto_registration.md)
- [#037-C: Model location 自動登録基盤](completed/037C_model_location_auto_registration.md)
- [#037-D: config_hook 手書き削減と互換整理](completed/037D_config_hook_manual_cleanup_and_compat.md)
- [#037: info ルーター自動登録と機能別ルーティング登録基盤の整理](completed/037_auto_router_registration_for_info_and_feature_policy.md)
- [#038: create_user スクリプトの auth 配下移設と Invoke タスク化](completed/038_auth_create_admin_task_relocation.md)
- [#039: Invoke 一覧で Arq worker タスクが二重表示される](completed/039_invoke_arq_task_duplicate_discovery.md)
- [#040: assets 関連 Invoke タスクが task discovery に載らない](completed/040_assets_invoke_tasks_not_registered.md)
- [#041: guides / エージェント向け指示の整合性監査と再編](completed/041_guides_and_agent_instructions_consistency_audit.md)
- [#042: auth ドキュメント整合性確認とリファクタリング範囲整理](completed/042_auth_documentation_alignment_and_refactor_scope.md)
- [#043: auth テスト標準化と consumer project 向け helper / guide 整理](completed/043_auth_testing_standardization_for_consumer_projects.md)
- [#044: auth test client の transaction dependency 対応](completed/044_auth_test_client_transaction_dependency_support.md)
- [#045: arq 資料の運用導線と現行実装の整合性確認](completed/045_arq_documentation_alignment_and_operator_paths.md)
- [#046: ArqConfig の未使用設定と runtime 表示の整理](completed/046_arq_config_dead_fields_and_runtime_cleanup.md)
- [#047: assets ドキュメント整合性確認とリファクタリング範囲整理](completed/047_assets_documentation_alignment_and_refactor_scope.md)
- [#048: tasks.worker-start の Redis 自動起動対応](completed/048_worker_start_redis_auto_bootstrap.md)
- [#049: Arq worker 定義の feature 合成基盤](completed/049_arq_worker_registry_for_feature_composition.md)
- [#050: TaskLog retention cleanup を Arq cron で定期実行する](completed/050_tasklog_retention_cleanup_with_arq_cron.md)
- [#051: feature 配下ディレクトリ構成の棚卸しと整理方針策定](completed/051_feature_directory_structure_inventory_and_plan.md)
- [#052: ARQ worker build 前に model preload を行う](completed/052_arq_worker_model_preload_for_task_package_imports.md)
- [#053: Arq worker 解決を feature_registry ベースへ整理しつつ cron UX を維持する](completed/053_arq_definition_module_probe_should_not_import_parent_task_package.md)
- [#054: invoke task の `arq_cron` を `arq_defs.py` なしで自動登録する](completed/054_auto_register_invoke_arq_cron_without_arq_defs.md)
- [#055: worker 関連の実装・資料・テストの棚卸しと refactor 論点整理](completed/055_worker_related_refactor_inventory_and_alignment.md)
- [#056: assets の visibility 導入と asset-aware media 配信 endpoint 整備](completed/056_asset_visibility_and_media_delivery.md)
- [#057: auth の admin 向けユーザ管理と role ベース認可への整理](completed/057_auth_admin_user_management.md)
- [#058: task 一覧 API の task registry 再構築を起動時キャッシュへ置き換える](completed/058_task_api_registry_cache_for_list_endpoint.md)
- [#059: arq cron 実行で BaseException が worker を終了させうる](completed/059_arq_cron_baseexception_can_terminate_worker.md)
- [#060: cron 設定済み task 一覧を確認するための調査と実装方針](completed/060_cron_configured_task_listing.md)
- [#061: dashboard 同時アクセス時の API 遅延改善と phase 計測基盤](completed/061_dashboard_concurrent_api_latency_and_phase_instrumentation.md)
- [#062: /info の phase 深掘りと軽量レスポンス最適化](completed/062_info_endpoint_phase_deep_dive_and_lightweight_response.md)
- [#063: /info の応答項目見直しによる遅延削減](completed/063_info_endpoint_response_scope_reduction_for_latency.md)
- [#064: /info 全体レスポンスの process-local cache 導入](completed/064_info_full_response_process_local_cache.md)
- [#065: YouTube asset の thumbnail ファイル保存と手動切り替え機能](completed/065_youtube_thumbnail_asset_sync.md)
- [#066: AssetItemModel に source フィールドを追加する](completed/066_asset_source_field.md)
- [#067: assets 機能のリファクタリング — 後方互換残存・重複記述・パフォーマンス低下箇所](completed/067_assets_refactoring_backward_compat_duplicate_performance.md)
- [#068: invoke タスク機能のリファクタリング — 後方互換残存・重複記述・パフォーマンス・資料不一致](completed/068_invoke_refactoring_backward_compat_duplicate_docs.md)
- [#069: auth リファクタリング — 後方互換残存・重複・パフォーマンス・資料不一致](completed/069_auth_refactoring_backward_compat_duplicate_performance.md)
- [#070: `fast_domain.shared` モジュールの削除](completed/070_remove_shared_module.md)
- [#071: API 経由のタスク非同期実行とステータス通知](completed/071_async_task_execution_via_api.md)
- [#072: asset detail テーブルの unique 制約 / index 定義の整合](completed/072_asset_detail_unique_index_alignment.md)
- [#073: assets タスクのセッション/トランザクション競合（複数サービス）](completed/073_youtube_thumbnail_sync_session_commit_conflict.md)
- [#074: `fast_domain.decorators` 互換レイヤーの削除](completed/074_remove_decorators_compat_layer.md)
- [#075: `docs/issue/` ディレクトリを `docs/issues/` に改名する](completed/075_rename_docs_issue_to_docs_issues.md)
- [#076: Link asset のサイト死活確認とスクリーンショット保存](completed/076_link_asset_site_health_check_and_screenshot.md)
- [#077: TaskLog の started_at / finished_at にタイムゾーン型を付与する](completed/077_datetime_timezone_tasklog_columns.md)
- [#078: Dependabot 脆弱性対応（7パッケージ・9件）](completed/078_dependabot_vulnerability_remediation.md)
- [#079: Invoke-Arq on-demand timeout metadata と TaskLog 終端状態保護](completed/079_invoke_arq_on_demand_timeout_and_tasklog_finalization.md)
- [#080: assets task namespace reorganization](completed/080_assets_task_namespace_reorganization.md)
- [#081: link task default limits and screenshot cron merge](completed/081_link_task_default_limits_and_screenshot_cron_merge.md)
- [#082: youtube thumbnail pending cron merge](completed/082_youtube_thumbnail_pending_cron_merge.md)
- [#083: move TaskLog cleanup under tasks namespace](completed/083_move_task_log_cleanup_under_tasks_namespace.md)
- [#084: balanced_fetch_for_scheduled_tasks](completed/084_balanced_fetch_for_scheduled_tasks.md)
- [#087: production_auth_safety_defaults](completed/087_production_auth_safety_defaults.md)
- [#088: external_url_fetch_ssrf_controls](completed/088_external_url_fetch_ssrf_controls.md)
- [#089: playwright_screenshot_sandbox_and_limits](completed/089_playwright_screenshot_sandbox_and_limits.md)
- [#090: upload_and_image_processing_dos_limits](completed/090_upload_and_image_processing_dos_limits.md)
- [#091: production_entrypoint_reload_and_docs_policy](completed/091_production_entrypoint_reload_and_docs_policy.md)
- [#092: dependency_audit_before_production](completed/092_dependency_audit_before_production.md)
- [#093: asset_failed_retry_policy](completed/093_asset_failed_retry_policy.md)
- [#094: auth_user_bio_profile_field](completed/094_auth_user_bio_profile_field.md)
- [#095: Arq リファクタリング - task discovery 二重実行・小規模重複・資料不備](completed/095_arq_refactoring_duplicate_discovery_and_docs.md)
- [#096: assets task mode 引数と balanced 実装資料の整理](completed/096_assets_task_mode_and_balanced_docs_refactor.md)
- [#097: auth optional dependency と schema/docs 整理](completed/097_auth_optional_dependency_and_schema_docs_refactor.md)
- [#098: invoke guide 文字化けと互換残存の整理](completed/098_invoke_docs_mojibake_and_compat_cleanup.md)
- [#099: YouTube asset の yt-dlp ダウンロードタスク追加](completed/099_youtube_asset_download_task.md)
- [#100: YouTube asset API download E2E check script](completed/100_youtube_asset_api_download_e2e_script.md)
- [#101: Video asset verification API E2E check script](completed/101_video_asset_verification_api_e2e_script.md)
- [#102: assets 機能のリファクタリング — パフォーマンス・セキュリティ・構造化・テスト不足の棚卸し](completed/102_assets_refactoring_perf_security_structure_tests.md)
- [#103: assets sync service の追加並列化設計](completed/103_assets_sync_additional_parallelization.md)
- [#104: YouTube download request lifecycle status](completed/104_youtube_download_request_lifecycle_status.md)
- [#105: YouTube download request parallel enqueue](completed/105_youtube_download_request_parallel_enqueue.md)
- [#106: `*_e2e.py` runtime check の自動オーケストレーションと poetry コマンド整備](completed/106_e2e_runtime_orchestration_for_agents.md)
- [#107: YouTube asset download API リファクタリング候補の整理と第一弾対応](completed/107_youtube_download_api_refactor_candidates.md)
- [#108: YouTube download request enqueue/cancel lifecycle の整理](completed/108_youtube_download_request_enqueue_cancel_lifecycle.md)
- [#109: YouTube asset の download 済み media を削除する endpoint / task](completed/109_youtube_downloaded_media_delete.md)
- [#110: PostgreSQL / pgAdmin のサーバ起動時 Docker 自動起動](completed/110_postgres_pgadmin_auto_start.md)
- [#111: YouTube short URL support](completed/111_youtube_short_url_support.md)
- [#113: assets_tag_followup_api_contract](completed/113_assets_tag_followup_api_contract.md)
- [#114: repom logging handler migration](completed/114_repom_logging_migration.md)
- [#115: remove fast-domain logging wrapper](completed/115_remove_fast_domain_logging_wrapper.md)
- [#116: auth access token のクライアント検証契約と JWKS 対応](completed/116_auth_jwt_verification_contract_and_jwks.md)
- [#117: auth JWT 運用タスクの追加](completed/117_auth_jwt_ops_tasks.md)
- [#118: auth リファクタリング — JWT 運用機能追加後の重複・デッドコード・構造論点](completed/118_auth_refactoring_jwt_ops_followup.md)
- [#119: invoke の `_Tee` ラッパが `isatty()` を持たず TTY 配下でも色が無効化される](completed/119_invoke_tee_missing_isatty_breaks_color_detection.md)
- [#120: auth API routes の endpoint 単位分割](completed/120_auth_api_routes_endpoint_split.md)
- [#121: auth DynamicDependency 機構の置換検討と撤去](completed/121_auth_dynamic_dependency_removal.md)
- [#122: auth.doctor の `--color` option を削除する](completed/122_auth_doctor_remove_color_option.md)
- [#123: dependency inventory update and cleanup](completed/123_dependency_inventory_update_and_cleanup.md)
- [#124: YouTube runtime E2E purge can fail on Windows file lock](completed/124_youtube_e2e_windows_purge_file_lock.md)
- [#125: auth login rate limit contract](completed/125_auth_login_rate_limit_contract.md)
- [#127: arq / invoke リファクタリング — パフォーマンス・セキュリティ・互換残存・共通化・デッドコード棚卸し](completed/127_arq_invoke_refactoring_perf_security_compat.md)
- [#130: Poetry から uv へのパッケージマネージャ移行](completed/130_migrate_package_manager_from_poetry_to_uv.md)
- [#128: files / endpoints リファクタリング — パフォーマンス・セキュリティ・互換残存・共通化・デッドコード棚卸し](completed/128_files_endpoints_refactoring_perf_security_compat.md)
- [#133: PostgreSQL / Redis Docker auto-start ロジックを repom に集約する](completed/133_move_docker_auto_start_logic_into_repom.md)
- [#134: ArqConfig の Redis 接続フィールドを repom.config.redis に一本化する](completed/134_unify_arq_redis_settings_with_repom_redis_config.md)
- [#135: BaseRepository introspection ヘルパーを repom 側に公開する](completed/135_expose_repository_introspection_helpers_in_repom.md)
- [#136: DB 情報収集ロジックを repom 側に共通化する](completed/136_share_database_info_collection_with_repom.md)
- [#137: Config 基底クラスを repom 側に一本化する（最後に実施 — mine-py workspace 横断調整が必要）](completed/137_consolidate_config_base_class_into_repom.md)
- [#138: asset link repository helper を fast-domain assets に追加する](completed/138_asset_link_repository_helpers.md)
- [#139: image asset link lifecycle helper を fast-domain assets に追加する](completed/139_image_asset_link_lifecycle_helpers.md)
- [#140: uploaded asset create-or-link helper と role-aware title resolver を追加する](completed/140_asset_create_followup_uploaded_helpers_and_role_title.md)
- [#141: 例外 contract と FastAPI handler helper を fast-domain に追加する](completed/141_exception_contract_and_handler_helpers.md)
- [#142: asset link cleanup registry を fast-domain assets に追加する](completed/142_asset_link_cleanup_registry.md)
- [#143: child thumbnail asset ingestion loop を fast-domain assets に追加する](completed/143_child_thumbnail_asset_ingestion_loop.md)
- [#144: #138-#143 で追加した asset/exception helper のリファクタリング棚卸し](completed/144_fast_domain_asset_helpers_refactoring_post_138_143.md)
- [#145: asset link registry batch cleanup dispatch](completed/145_asset_link_registry_batch_cleanup_dispatch.md)
- [#146: consumer asset link 向け observability helper を追加する](completed/146_asset_observability_helpers_for_consumer_links.md)
- [#147: Invoke task 向け CLI parameter helper を追加する](completed/147_task_cli_param_helpers.md)
- [#148: multipart asset upload の meta field parser を public helper 化する](completed/148_public_asset_meta_field_parser.md)
- [#149: config_hook / logging などの共通基盤を独立パッケージとして公開する調査と方針策定](completed/149_extract_shared_infra_to_standalone_package.md)
- [#150: fast-domain logging import を basekit 前提で整理する](completed/150_migrate_fast_domain_logging_to_basekit.md)
- [#151: basekit dependency を GitHub direct dependency に切り替える](completed/151_use_github_direct_dependency_for_basekit.md)
- [#152: basekit discovery utilities を fast-domain で利用する](completed/152_adopt_basekit_discovery_utilities.md)
- [#153: ruff import sort baseline を整理する](completed/153_ruff_import_sort_baseline.md)
- [#155: Dependabot idna alert remains open for deleted poetry.lock](completed/155_dependabot_idna_alert_stale_poetry_lock.md)
- [#156: repom runtime env override helpers を fast-domain config_hook に適用する](completed/156_apply_repom_runtime_env_overrides.md)
- [#157: Docker auto-start runtime env override を追加する](completed/157_docker_autostart_runtime_env_overrides.md)
