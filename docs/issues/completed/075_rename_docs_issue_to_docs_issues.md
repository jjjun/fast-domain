# Issue 075: `docs/issues/` ディレクトリを `docs/issues/` に改名する

## ステータス
- **作成日**: 2026-04-19
- **優先度**: 低
- **複雑度**: 中

## 問題説明

現在 issue 管理ディレクトリは `docs/issues/` という単数形になっている。  
複数の issue を管理するディレクトリとして `docs/issues/` という複数形に統一したい。

ディレクトリの改名は広範なパス参照の変更を伴うため、参照切れを防ぐために事前に影響範囲を整理する。

---

## 影響範囲

### 1. ディレクトリ本体

| 対象 | 変更前 | 変更後 |
|------|--------|--------|
| ディレクトリ | `docs/issues/` | `docs/issues/` |
| アクティブ | `docs/issues/active/` | `docs/issues/active/` |
| 完了済み | `docs/issues/completed/` | `docs/issues/completed/` |
| インデックス | `docs/issues/README.md` | `docs/issues/README.md` |

### 2. 外部ファイル（ディレクトリ外からの参照）

以下のファイルが `docs/issues/` を参照しており、改名後に更新が必要。

#### `.github/copilot-instructions.md`
- L79: `docs/issues/active/` への参照

#### `AGENTS.md`
- L90: `docs/issues/active/`
- L91: `docs/issues/completed/`
- L97: `docs/issues/active/`

#### `docs/proposals/README.md`
- L59: `docs/issues/`
- L128: `docs/issues/active/`

#### `docs/ideas/README.md`
- L137: `docs/issues/active/`
- L139: `docs/issues/completed/`
- L205: `docs/issues/active/`
- L216: `docs/issues/README.md`

### 3. `docs/issues/completed/` 内のクロス参照

`completed/` 配下の多くのファイルが `docs/issues/active/` や `docs/issues/completed/` を絶対パス形式で参照している。  
grep で確認した主な対象ファイル（代表的なもの）:

| ファイル | 参照箇所数（概算） |
|----------|---------|
| `017_redis_port_hardcoded_values.md` | 2 |
| `021_exec_env_conditional_db_type_not_applied.md` | 1 |
| `032_separate_asset_and_file_upload_locations.md` | 1 |
| `033_standalone_runtime_check_and_sqlite_bootstrap.md` | 1 |
| `034_startup_hooks_and_lifespan_policy.md` | 2 |
| `036_sync_asset_ingestion_service_for_tasks.md` | 2 |
| `037_auto_router_registration_for_info_and_feature_policy.md` | 4 |
| `039_invoke_arq_task_duplicate_discovery.md` | 1 |
| `042_auth_documentation_alignment_and_refactor_scope.md` | 1 |
| `045_arq_documentation_alignment_and_operator_paths.md` | 6 |
| `046_arq_config_dead_fields_and_runtime_cleanup.md` | 1 |
| `050_tasklog_retention_cleanup_with_arq_cron.md` | 3 |
| `051_feature_directory_structure_inventory_and_plan.md` | 3 (絶対パス付き) |
| `055_worker_related_refactor_inventory_and_alignment.md` | 4 |
| `056_asset_visibility_and_media_delivery.md` | 3 |
| `057_auth_admin_user_management.md` | 1 |

> 注意: `completed/` 内の参照は過去の履歴として残すことが多く、  
> 更新優先度は外部ファイルよりも低い。ただし参照切れを明示的に残すと  
> 将来の調査コストになるため、一括置換が望ましい。

### 4. スコープ外（変更不要）

- `submod/repom/.github/copilot-instructions.md`: repom 側の `docs/issues/` を指しており、fast-domain のパスではない
- `submod/repom/AGENTS.md`: 同上
- `submod/repom/docs/issues/`: repom 自身の issue ディレクトリ。今回の改名対象外

---

## 実装計画

### Step 1: ディレクトリ改名

```bash
git mv docs/issue docs/issues
```

### Step 2: 外部ファイルの参照更新（4ファイル）

以下を一括で `docs/issues/` → `docs/issues/` に置換する:

- `.github/copilot-instructions.md`
- `AGENTS.md`
- `docs/proposals/README.md`
- `docs/ideas/README.md`

### Step 3: `docs/issues/completed/` 内のクロス参照更新

`docs/issues/completed/` 配下の全ファイルに対して  
`docs/issues/` → `docs/issues/` を一括置換する。

### Step 4: `docs/issues/README.md` 内の自己参照確認

`docs/issues/README.md` (改名後 `docs/issues/README.md`) の内容を確認し、  
自己参照やリンクを修正する。

### Step 5: 動作確認

- `grep -r "docs/issue[^s]"` でパターンが残っていないことを確認
- `docs/guides/` に `docs/issues/` への参照がないか確認

---

## 参考

- 現行の issue ディレクトリ構成: `docs/issues/active/`, `docs/issues/completed/`
- 参照元の全体 grep 結果: 合計 94 matches（fast-domain リポジトリ内）
- repom 側の参照は別カウント（変更不要）
