# Issue: TaskLog retention cleanup を Arq cron で定期実行する

## ステータス
- **作成日**: 2026-03-29
- **優先度**: 中
- **複雑度**: 中
- **状態**: Active

## 背景

`invoke` の task 実行ログは `TaskLog` として `task_logs` テーブルに保存される。
現状は保存上限や retention の仕組みがなく、古いログは蓄積し続ける。

今回の相談では、不要になった古い task ログを定期削除したい。
要件のたたき台は次の通り。

- `created_at` が 1 カ月前より古い `TaskLog` を削除する
- 削除処理は task として実装する
- `arq` の cron で毎日 9:00 に自動実行する

すり合わせ結果:

- 「1 カ月前」は 30 日で扱う
- 将来 15 日などへ変えやすいよう、保持日数は設定しやすい形にする
- 既定では `is_running=True` は削除対象外にする
- ただし全体削除を有効にするフラグを持てるようにする
- 保持日数の既定値は `config` に持ち、task 引数で override できるようにする
- 全体削除フラグは CLI からの手動操作に限定する
- 保持日数の既定値は `src/fast_domain/invoke/config.py` の `TaskConfig` に置く
- retention task 自身の過去ログも削除対象に含めてよい
- timezone 論点はこの issue では扱わず、必要なら Arq 側の別論点とする

## 現状調査

### 1. TaskLog 基盤はすでにある

- `TaskLog` モデルは `created_at` を持ち、テーブル名は `task_logs`
- `TaskLogManager` は create / update / finalize / running 判定まで提供している
- `TaskLogRepository` は create / latest 取得 / list filter はあるが、retention 向けの削除 API はまだない

確認ファイル:

- `src/fast_domain/invoke/models.py`
- `src/fast_domain/invoke/manager.py`
- `src/fast_domain/invoke/repository.py`

### 2. invoke task を Arq cron に載せる仕組みはすでにある

- `@task(..., arq_cron={...})` で cron metadata を task object に付与できる
- `register_invoke_task_crons(...)` が task package から `arq_cron` 付き task を拾い、worker registry に cron 登録する
- `fast_domain.tasks.arq_defs` は `fast_domain.tasks` 配下の task を cron bridge 対象として読み込む

確認ファイル:

- `src/fast_domain/invoke/decorators.py`
- `src/fast_domain/arq/invoke_bridge.py`
- `src/fast_domain/tasks/arq_defs.py`

### 3. worker 側の cron 有効化は既存方針に乗れる

- worker は `fast_domain_config.get_arq_definition_packages()` から `*.arq_defs` を集約する
- `config.arq.cron_enabled = True` のときだけ cron job が worker に載る
- `tasks.worker-start` は `FAST_DOMAIN_ARQ_CRON_ENABLED=1` を付けて Arq worker を起動する

確認ファイル:

- `src/fast_domain/config.py`
- `src/fast_domain/arq/worker_builder.py`
- `src/fast_domain/arq/tasks/tasks.py`
- `src/fast_domain/config_hook.py`

### 4. 既存実装の近い前例

- assets では `@task(track=True, arq_cron={...})` で定期実行 task を定義済み
- invoke-arq bridge の unit / integration test も存在する

確認ファイル:

- `src/fast_domain/assets/tasks/assets.py`
- `tests/unit_tests/arq/test_invoke_bridge.py`
- `tests/integration_tests/invoke/test_arq_cron_bridge.py`

## 問題説明

`TaskLog` は運用上の観測には有用だが、古いログを無制限に保持する必要は薄い。
このままでは `task_logs` が増え続け、DB 容量と参照ノイズが増える。

一方で、既存設計には次の前提がある。

- task の自動発見は feature declaration と `config.get_task_packages()` ベース
- cron 登録は `arq_defs` と invoke-arq bridge を使う
- `TaskLog` の running 状態は duplicate check や API の表示にも利用される

そのため、単純な SQL 追加ではなく、既存の task / arq の extension point に沿って実装する必要がある。

## 第一案

### 実装方針

1. `fast_domain.tasks` 配下に TaskLog retention 用 task を追加する
2. task 本体では `created_at` が cutoff より古い `TaskLog` を削除する
3. task には `@task(track=True, arq_cron={"hour": 9, "minute": 0})` を付ける
4. 既存の `fast_domain.tasks.arq_defs` から cron bridge に拾わせる
5. 削除件数・cutoff・除外条件を返し、TaskLog に結果を残す

### 想定配置

- `src/fast_domain/tasks/...`
- 既存の `src/fast_domain/tasks/arq_defs.py` は変更最小、または変更不要の想定

### 想定する削除条件の初期案

- 基本条件: `created_at < cutoff`
- cutoff 初期案: `now - timedelta(days=30)`
- 初期案では `is_running=True` の行は除外する
- 保持日数の既定値は `config` に持ち、task 引数で差し替えられるようにする
- 既定値の置き場所は `TaskConfig` とする
- `is_running=True` を含めた全体削除は CLI からの明示フラグ時のみ可能にする

`is_running=True` の除外は、安全側の初期方針。
stale な running フラグの自動修正は `TaskLogManager.get_running_task_names()` に存在するが、retention task 側で古い running 行まで消すと duplicate check の前提に影響する可能性がある。

## 要確認論点

### 1. 「1カ月前」の定義

- 決定: 30 日経過で削除
- 補足: 将来 15 日などへ変更しやすいよう、保持日数の既定値は `TaskConfig` に持つ
- 補足: 一時的な変更は task 引数で override できるようにする

### 2. `is_running=True` の古いレコードをどう扱うか

- 決定: 既定では安全のため削除対象外にする
- 追加要件: 明示フラグで `is_running=True` を含めた全体削除も可能にする
- 制約: 全体削除フラグは CLI 操作に限定し、定期 cron 実行では使わない

### 3. task 自身のログ保持との関係

- 決定: retention task 自身の過去ログも削除対象でよい

### 4. 9:00 のタイムゾーン

- この issue ではスコープ外
- 必要なら Arq 側の timezone 対応として別論点で扱う

## 実装計画

1. retention task の責務を確定する
2. `TaskConfig` に retention 日数の既定値を持つ項目を追加する
3. task 引数で retention 日数を override できるようにする
4. `TaskLog` 削除処理を repository または task 内 helper に追加する
5. `@task(track=True, arq_cron={"hour": 9, "minute": 0})` の task を `fast_domain.tasks` 配下に実装する
6. `is_running=True` を除外する既定動作と、CLI 限定の全体削除フラグを整理する
7. task 実行結果の返却形式を決める
8. unit test を追加する
9. integration test で invoke-arq cron bridge 経由の登録と実行を確認する
10. guide または運用ドキュメントに retention task の扱いを追記する

## テスト計画

### Unit Test

- retention 条件に合う古いログだけが削除される
- cutoff 境界のログが期待どおり残る/消える
- `is_running=True` のログが既定で除外されることを確認する
- 全体削除フラグ有効時は `is_running=True` も削除対象になることを確認する
- `TaskConfig` の保持日数既定値が task 実行に反映されることを確認する
- task 引数 override が `TaskConfig` 既定値より優先されることを確認する
- 全体削除フラグが CLI 用の引数としてのみ使われることを確認する
- task の返却結果に削除件数と cutoff が含まれることを確認する

### Integration Test

- `@task(..., arq_cron=...)` の metadata が bridge で cron 登録される
- cron wrapper 実行で retention task が起動し、TaskLog に結果が残る
- 実 DB 上で古い `TaskLog` が削除される

## 完了基準

- retention 用 invoke task が追加されている
- 毎日 9:00 の Arq cron に乗る
- 1 カ月超の `TaskLog` を削除できる
- 保持日数を変えやすい形で指定できる
- 保持日数の既定値が `TaskConfig` で管理される
- task 引数で保持日数を override できる
- `is_running=True` 除外が既定になっている
- 必要時のみ CLI 操作で全体削除フラグを指定して動作を切り替えられる
- 削除条件の設計判断がドキュメント化されている
- unit / integration test が追加されている

## すり合わせしたい点

- retention task の task 名と配置場所を `fast_domain.tasks` 標準でよいか
- `TaskConfig` の項目名を `task_log_retention_days` にするか別名にするか
- CLI 限定フラグの名前を `include_running` にするか別名にするか

## 関連ドキュメント

- `docs/guides/README.md`
- `docs/guides/testing/README.md`
- `docs/guides/invoke/README.md`
- `docs/guides/invoke/tracked_task.md`
- `docs/guides/arq/README.md`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/feature/feature_declaration_guide.md`

## 関連 Issue

- `docs/issue/completed/028_invoke_arq_integration.md`
- `docs/issue/completed/029_create_invoke_task_for_arq_bridge.md`
- `docs/issue/completed/049_arq_worker_registry_for_feature_composition.md`
