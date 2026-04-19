# Issue #018: invoke info タスクが PostgreSQL 未起動時に停止する

## ステータス
- **作成日**: 2026-03-06
- **完了日**: 2026-03-06
- **優先度**: 高
- **複雑度**: 中
- **状態**: ✅ 解決済み

## 問題説明
`config.db_type = 'postgres'` に変更し、PostgreSQL コンテナが停止している状態で以下コマンドを実行すると、
初期ログ出力後に処理が止まって見える。

- `poetry run invoke repom.info`
- `poetry run invoke dev.fast-domain-info`

確認できたログ上の最終地点は以下。

- `Task tracking enabled, using TrackedExecutor`
- `repom.repom.database.database.get_sync_engine: Sync engine created: postgresql+psycopg://...`

## 期待される動作
- PostgreSQL 未起動でも info 系タスクはハングせず、短時間で終了する。
- 接続不可時は明確なエラーメッセージを表示し、復旧手順（例: `invoke repom.postgres.start`）を案内する。
- 少なくとも `repom.info` / `dev.fast-domain-info` は、DB本体接続を必須にせず情報表示を継続できる。

## 調査結果（原因仮説）
1. `invoke` 実行時に `TrackedExecutor` が有効化される。
2. `TrackedExecutor.execute()` の先頭で TaskLog 作成 (`_create_task_log`) が走る。
3. TaskLog 作成は `DatabaseManager().get_sync_transaction()` を使い、PostgreSQL 接続を即時要求する。
4. PostgreSQL が未起動だと、この接続フェーズで待機が発生し、info タスク本体まで到達しない。

補足:
- `invoke.yaml` でも `tasks.executor_class: fast_domain.invoke.executor.TrackedExecutor` が指定されている。
- `config.tasks.enable_tracking` に依存しない経路でも追跡 executor が適用される。

## 影響範囲
- 直接影響: `invoke` で実行する全タスク（特に info/診断系）
- 間接影響: SQLite -> PostgreSQL 移行初期フェーズの作業性低下

## 修正プラン
1. **実行経路の整理**
   - `TrackedExecutor` の適用条件を 1 箇所に統一する。
   - `invoke.yaml` と `loader.py` の二重指定を解消し、設定意図を明確化する。

2. **接続失敗時の早期失敗化**
   - TaskLog 用 DB セッション取得時に PostgreSQL 接続タイムアウトを短くする。
   - `OperationalError` / 接続系例外を握りつぶさず、明示的なエラーを返す。

3. **info 系タスクの耐障害性向上**
   - `repom.info` と `dev.fast-domain-info` は、DB追跡失敗時に非追跡モードで継続できる設計を検討する。
   - 代替案: info 系のみ追跡対象外（allowlist/denylist）を導入する。

4. **検証と回帰テスト追加**
   - PostgreSQL 停止時に `invoke repom.info` / `invoke dev.fast-domain-info` が 10 秒以内に終了するテストを追加。
   - PostgreSQL 起動時に従来どおり TaskLog 記録が行われることを確認する。

## 完了基準
- PostgreSQL 停止時でも `invoke repom.info` がハングせず終了する。
- PostgreSQL 停止時でも `invoke dev.fast-domain-info` がハングせず終了する。
- 挙動を説明するログ/エラーメッセージが追加されている。
- 起動時（PostgreSQL 利用可能時）の TaskLog 記録に回帰がない。

## 関連ファイル
- `src/fast_domain/invoke/executor.py`
- `src/fast_domain/invoke/loader.py`
- `invoke.yaml`
- `submod/repom/repom/database.py`
- `submod/repom/repom/scripts/repom_info.py`

