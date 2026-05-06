# Proposals Directory

## 目的

`docs/proposals/` は、`fast-domain` から他パッケージ・他リポジトリ・関連プロジェクトへ向けて出す
**修正提案 / 仕様調整 / 運用依頼** を整理するための場所です。

主な用途:

- downstream project への修正提案
- `repom` / `mine-py` / 周辺 package との仕様調整
- 「原因は fast-domain にあるが、project-side での回避や受け口調整も必要」という論点の切り出し
- framework 側 / project 側の責務分離を明確にするための提案文書化

proposal は「実装事実」ではありません。現行仕様の判断は引き続き `docs/guides/` を優先してください。

---

## issue / guides / proposals との違い

### `issue/`

- fast-domain リポジトリ内で実装・修正する具体タスク
- 作業追跡、完了条件、実装記録を持つ

### `guides/`

- 現行の使い方・推奨運用・設定方法
- downstream project や AI エージェントが参照する実用ガイド

### `proposals/`

- 他 package / 他 repo / 関連 project に向けた提案
- まだ相手側の合意や実装が完了していない論点を、共有可能な Markdown として残す

---

## 使うべき場面

次のいずれかに当てはまる場合は proposal 化を検討します。

1. `fast-domain` だけでは完結せず、相手側 project の変更や判断が必要
2. downstream project 向けに、変更理由・影響範囲・移行方針を明文化したい
3. issue にすると fast-domain 内部タスクに見えてしまい、責務境界が曖昧になる
4. guide に書くにはまだ未確定だが、議論用の共有文書として残したい

逆に、次の場合は proposal ではなく別ディレクトリを使います。

- fast-domain 内部の実装タスク管理が主目的: `docs/issues/`
- 現行仕様の確定ガイド: `docs/guides/`
- 設計背景は必要に応じて `docs/guides/` の該当ガイドに統合して記録
- 論点が未確定な場合は、まず `docs/issues/active/` に仮説と確認事項を整理する

---

## ファイル構成ルール

- 配置先: `docs/proposals/`
- 常設ファイル:
  - `README.md`
  - `_template.md`
- proposal 本文:
  - `NNN_<target>_<slug>.md`

### 命名規則

- `NNN`: 3 桁連番
- `target`: 提案先 package / project の識別子
- `slug`: テーマを表す snake_case

例:

- `001_fast_domain_thumbnail_sync_status_enum_persistence.md`
- `002_mine_py_adjust_asset_api_contract.md`
- `003_repom_config_hook_alignment.md`

### 連番ルール

- `README.md` と `_template.md` を除く `.md` の最大番号 + 1 を使う
- 欠番は無理に再利用しない
- 過去 proposal は履歴として残す

---

## ステータスの目安

proposal の metadata table では、次の値を目安に使います。

- `draft`: 作成中。まだ共有前
- `proposed`: 提案として共有済み
- `accepted`: 方針合意済み
- `implemented`: 相手側または関係側で反映済み
- `rejected`: 採用しない判断
- `withdrawn`: 提案を取り下げ

必要なら proposal 内の `Decision` セクションで補足します。

---

## ワークフロー

### 1. 提案を書く

- `_template.md` をコピーして新規作成
- 背景、現状、提案内容、影響範囲、関連ファイルを明記する
- 1 proposal 1 論点を基本にする

### 2. 相手側との責務境界を明示する

- fast-domain 側でやること
- target project 側でやること
- どちらでもない前提・制約

を分けて書きます。

### 3. 必要に応じて issue 化する

proposal の結果、fast-domain 側で作業が必要になったら `docs/issues/active/` に起票します。

### 4. 実装後は guide へ還元する

- 運用ルール・実装判断の背景ともに、`docs/guides/` の該当ガイドへ統合します。

proposal 自体は履歴として残して構いません。

---

## 書き方の指針

- 文章は相手 repo にそのまま共有できる粒度で書く
- 実装コード全文ではなく、論点と契約を中心に書く
- `Current state` と `Proposed change` を分ける
- 影響範囲と migration / rollout 観点を明記する
- 関連ファイルは `fast-domain` 側と target 側の両方を列挙する

proposal が確定ガイドに変わったら、guide へ昇格させて proposal にはリンクだけ残します。

---

## 現在の proposal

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

---

最終更新: 2026-05-06
