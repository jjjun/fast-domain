# Issue #049: Arq の job / cron 宣言を Invoke と揃えるための registry / builder 整備

## ステータス
- **作成日**: 2026-03-29
- **優先度**: 中
- **複雑度**: 中
- **状態**: Active（Phase 2-3 の最小実装まで完了）
- **最終更新**: 2026-03-29

## 背景

現行の Arq worker 登録は `config.arq.worker_module` に単一の
`WorkerSettings` import path を指定し、Arq CLI からその 1 クラスを起動する
方式になっている。

従来の既定 worker は次に集約されていた。

- `src/fast_domain/assets/tasks/arq_worker.py`
  - `verify_asset_job`
  - `verify_failed_assets_job`
  - `verify_stale_assets_job`
  - `cron_jobs`
  - `redis_settings`

現在はこの構成から移行し、builder entrypoint
`src/fast_domain/arq/worker.py` と
`src/fast_domain/assets/tasks/arq_defs.py` を正準導線としている。

この方式は最小構成としては分かりやすいが、次の課題がある。

1. feature ごとの job / cron 宣言が 1 つの worker module に集約されやすい
2. consumer project が fast-domain 既定 worker を拡張しづらい
3. invoke task は `@task` で宣言できるのに、Arq job / cron は宣言方式が揃っていない
4. 将来的に「task / job / cron を近い書き味で一箇所に置く」方向へ進めにくい

一方で、Arq は invoke と違って最終的に `functions` / `cron_jobs` /
`redis_settings` を持つ `WorkerSettings` へ合成する必要がある。
そのため、invoke と同じ体験を目指すとしても、先に worker 合成基盤を整理しないと
decorator だけ先行しても運用が不安定になる。

## 現行実装の前提

### invoke 側

invoke は次の 3 層で整理されている。

1. 宣言
- `fast_domain.invoke.task` decorator

2. discovery / loading
- `config.get_task_packages()`
- `fast_domain.invoke.loader.load_tasks_from_config()`

3. 実行
- CLI: invoke
- API: task routes / service / manager

### arq 側

arq は現状、次の構成で動いている。

1. 設定
- `config.arq.worker_module`
- `config.arq.cron_enabled`

2. 起動
- `poetry run invoke tasks.worker-start`
- 実体は `poetry run arq <worker_module>`

3. worker 実装
- 単一 `WorkerSettings` が `functions` / `cron_jobs` / `redis_settings` を持つ

この差により、invoke は feature 単位の宣言と読み込みがしやすい一方、
arq は「最終 worker をどう作るか」が先に露出している。

## 問題設定

将来的に次を実現したい。

- user は `task` / `job` / `cron` を近い流れで定義できる
- feature ごとの宣言を散らさず、同じパッケージ群に置ける
- fast-domain 既定 job と consumer project 独自 job / cron を合成できる
- 最終的な worker 起動導線は 1 つの `WorkerSettings` に集約できる

ただし、ここで重要なのは「decorator を導入すること」自体ではなく、
**宣言 -> discovery -> build -> worker 起動**
の流れを invoke と同じ思想で整えることである。

## この issue の目的

この issue では、Arq を将来的に decorator 方式でも扱えるようにするために、
まず必要な registry / builder / discovery の標準導線を定義する。

狙いは次の 4 点。

1. feature ごとに Arq job / cron を宣言できる構造を作る
2. consumer project が fast-domain 標準 worker を壊さず拡張できるようにする
3. invoke と同様に「宣言と読み込み」の責務を分離する
4. その上で、薄い decorator を安全に導入できる状態を作る

## 方針

### 基本方針

decorator をいきなり主役にしない。

まずは次の責務を分ける。

1. **宣言**
- feature 側が job / cron 定義を表明する

2. **discovery**
- 設定や feature declaration に基づき、Arq 定義モジュールを収集する

3. **registry**
- 各 module から job / cron metadata を集める

4. **builder**
- registry から最終 `WorkerSettings` を組み立てる

5. **worker entrypoint**
- Arq CLI から起動される単一 `WorkerSettings` を提供する

### decorator の位置づけ

decorator は **宣言の書き味を整えるための薄い層** とする。

避けたい構成:

- import 時の副作用だけでグローバル registry に自動登録される
- decorator が `WorkerSettings` 組み立てまで暗黙に背負う
- `cron_enabled` や feature on/off が import 時副作用に埋もれる

目指す構成:

- decorator は function に metadata を付けるだけ
- 実際の収集は discovery / registry が行う
- `cron_enabled` や namespace, naming policy は builder 側で確定する

## 提案する改善ステップ

### Phase 1: Arq 定義の標準インターフェースを作る

feature ごとの Arq 定義 module を置けるようにする。

例:

- `fast_domain.assets.tasks.arq_defs`
- `fast_domain.invoke.tasks.arq_defs`
- `my_project.tasks.arq_defs`

この module は正準として `register_arq(registry)` を提供する。

```python
def register_arq(registry):
    registry.job(verify_asset_job)
    registry.cron(verify_failed_assets_job, minute=0)
```

この方式を正準とする理由:

- import side effect を避けつつ、宣言境界を module 単位で明示できる
- metadata 配列方式より拡張余地があり、設計初期の変更に耐えやすい
- 将来 decorator を導入しても、その収集先を `registry` に統一できる
- consumer project 側で helper や共通命名規則を使いやすい

`ARQ_JOBS` / `ARQ_CRON_JOBS` のような静的 metadata 配列方式は、
必要になった場合の補助記法としては検討可能だが、本 issue では正準にしない。

### Phase 2: worker registry / builder を導入する

`fast_domain.arq` 配下に次の共通部品を追加する。

- `worker_registry`
- `worker_builder`
- `worker_definitions` または `schemas`

想定責務:

- job 定義の収集
- cron 定義の収集
- job 名重複の検出
- cron 設定の build
- `config.arq.cron_enabled` の反映
- `RedisSettings` の共通生成
- 単一 `WorkerSettings` の組み立て

この段階では、まだ decorator 導入を必須にしない。
まずは explicit な関数登録で最終 worker 合成が成立することを優先する。

### Phase 3: Arq discovery を設定ベースで解決できるようにする

invoke の `config.get_task_packages()` に相当する Arq 側の解決導線を追加する。

候補:

- `config.arq.definition_packages`
- `config.get_arq_definition_packages()`

この解決では、次の両方を扱えるようにする。

- fast-domain 組み込み feature の Arq 定義
- consumer project 側の追加 Arq 定義

重要なのは、`config.arq.worker_module` しか持たない現状から、
「worker module を直接差し替える」以外の拡張導線を作ること。

この issue の方針として、最終的な worker 起動導線は
**builder entrypoint に寄せる**。

正準導線では、`config.arq.worker_module` は任意の custom
`WorkerSettings` を差し替えるための主要設定ではなく、
registry / builder で組み立てた単一 entrypoint を指す前提に寄せる。

### Phase 4: 薄い decorator を導入する

registry / builder / discovery が安定した後に、宣言を簡潔にするための
decorator を追加する。

例:

```python
from fast_domain.arq import arq_job, arq_cron


@arq_job
async def verify_asset_job(ctx, asset_id: int):
    ...


@arq_cron(minute=0)
async def verify_failed_assets_job(ctx):
    ...
```

この decorator は次だけを担当する。

- job 名
- cron metadata
- timeout / max_tries など Arq function metadata

逆に次は builder 側に残す。

- feature 有効/無効
- 全体 cron on/off
- worker 全体の settings 決定
- redis settings
- naming の衝突検知

### Phase 5: invoke / arq の橋渡しを整理する

Issue #029 の `create_invoke_task()` と接続し、
invoke task を Arq job / cron へ安全に載せる導線を整える。

ここではじめて、次の UX が意味を持つ。

- task を 1 回定義する
- 必要に応じて CLI/API/Arq から使う
- cron に載せるかどうかだけを追加宣言する

この段階まで進んでから、`task/job/cron` の宣言を本当に近づける。

## 採用したい設計原則

1. decorator は薄くする
- 書き味の改善は欲しいが、実行モデルの複雑さを隠しすぎない

2. import side effect を主導線にしない
- 登録失敗時の原因追跡が難しくなるため

3. 最終 worker は 1 箇所で build する
- Arq CLI の前提に合わせる

4. job 名衝突は fail-fast にする
- enqueue 側は文字列名で呼ぶため、曖昧さを残さない

5. invoke と同じ「宣言と discovery の分離」を守る
- decorator を入れても loader / builder は別責務にする

## decorator 方式への評価

### 良い点

- invoke と近い体験にできる
- task / job / cron を同じ module 群に置きやすい
- feature 側の定義が読みやすくなる
- consumer project にとって導入ハードルが下がる

### 懸念点

- decorator 主導にしすぎると登録経路が見えにくい
- import の有無で登録状態が変わる設計は壊れやすい
- cron on/off と import タイミングが混ざると追跡しづらい
- `enqueue_job("name")` の文字列依存と rename 耐性が弱い
- 現状の `worker_module` 置換モデルと二重管理になりやすい

### 現時点の結論

decorator は最終目標としては有効。
ただし、先に registry / builder / discovery を作らずに導入すると、
「書き味は良いが worker 合成と障害解析が難しい」設計になりやすい。

そのため、この issue では decorator の可否ではなく、
**decorator を安全に採用できる基盤整備** を主対象にする。

## 実装計画

### Phase 1: 設計確定
- [x] Arq 定義 module の正準インターフェースを `register_arq(registry)` に決める
- [x] `registry.job()` / `registry.cron()` の最小 API を `name`, `timeout`, `max_tries`, `hour`, `minute` で始める
- [x] job 名の naming policy は関数名を既定とし、重複時は fail-fast にする
- [ ] `cron_enabled` を global のみで持つか、将来的に feature/job 単位まで広げるか決める
- [x] discovery 対象 module 名は `arq_defs` で固定する
- [x] `config.arq.worker_module` の正準導線を builder entrypoint に寄せる方針を決める

### Phase 2: 基盤追加
- [x] worker registry を実装する
- [x] worker builder を実装する
- [x] build 結果から `WorkerSettings` を生成する共通 entrypoint を作る
- [x] 既存 assets worker を registry/builder ベースへ移行する
- [x] builder entrypoint を既定の `config.arq.worker_module` にする

### Phase 3: discovery 追加
- [x] Arq definition packages の設定項目を追加する
- [x] feature declaration と統合した解決 API を追加する
- [ ] consumer project から追加定義をマージできるようにする
- [x] `tasks.worker-start*` を新導線に合わせる
- [x] guide 上の正準 worker module を builder entrypoint に更新する

### Phase 4: decorator 追加
- [ ] `arq_job` / `arq_cron` decorator を追加する
- [ ] decorator 非使用の explicit 定義方式も残す
- [ ] guide に「薄い decorator + builder」方針を記載する

### Phase 5: invoke との接続
- [ ] Issue #029 と責務分担を明確化する
- [ ] invoke task を Arq job / cron に橋渡しする API を定義する
- [ ] CLI / API / Arq の実行元差分を整理する

## テスト計画

### Unit Test
- [x] registry が job / cron metadata を収集できる
- [x] builder が `cron_enabled` に応じて `cron_jobs` を切り替える
- [x] job 名重複時に fail-fast する
- [ ] consumer project 由来の定義がマージされる
- [ ] decorator 付与 metadata が正しく収集される
- [x] builder entrypoint の `WorkerSettings` が設定どおりに構築される

### Integration Test
- [x] registry/builder ベースの `WorkerSettings` を Arq worker として起動できる
- [x] 既存 assets cron が新導線でも動作する
- [ ] consumer project 追加 job / cron が worker に載る
- [x] `tasks.worker-start` / `tasks.worker-start-no-cron` が新設計でも成立する
- [x] `poetry run arq <builder entrypoint>` が正準導線として成立する

## 完了基準

- [ ] feature ごとに Arq job / cron を宣言する標準導線が定義されている
- [ ] fast-domain 既定 job と consumer project job / cron を合成できる
- [x] 最終 worker が builder 経由で一貫して生成される
- [x] 正準 worker 起動導線が builder entrypoint に統一されている
- [ ] decorator は registry/builder 前提の薄い層として導入されている
- [ ] invoke と同じく「宣言と discovery の分離」が guide と実装で一致している
- [ ] Issue #029 と責務境界が整理されている

## 関連ガイド

- [Arq Guide](../../guides/arq/README.md)
- [Arq Integration](../../guides/arq/arq_integration.md)
- [Invoke Guide](../../guides/invoke/README.md)
- [Invoke Loader Guide](../../guides/invoke/loader.md)
- [Feature Declaration Guide](../../guides/feature/feature_declaration_guide.md)
- [Config Hook Guide](../../guides/config_hook.md)

## 関連 Issue

- [#028: Invoke と Arq の統合（現行実装ベース）](./028_invoke_arq_integration.md)
- [#029: create_invoke_task による Invoke-Arq ブリッジ](./029_create_invoke_task_for_arq_bridge.md)
- [#048: tasks.worker-start の Redis 自動起動対応](../completed/048_worker_start_redis_auto_bootstrap.md)

## メモ

- この issue は「decorator を作るか」だけを論点にしない
- 本質は、Arq を invoke と同じく宣言/発見/実行の層に分けること
- 先に registry / builder を整え、その後に decorator で書き味を揃える
- 将来的に `task / job / cron` を一箇所に寄せる場合も、この順序を崩さない
- 2026-03-29 決定: Arq 定義 module の正準インターフェースは `register_arq(registry)` とする
- 2026-03-29 決定: `registry.job()` / `registry.cron()` は最初は最小 API で始める
- 2026-03-29 決定: job 名は関数名を既定とし、重複は fail-fast とする
- 2026-03-29 決定: discovery 対象 module 名は `arq_defs` に固定する
- 2026-03-29 決定: `config.arq.worker_module` の正準導線は任意差し替えではなく builder entrypoint に寄せる
- 2026-03-29 進捗: Phase 2-3 の最小実装として registry / builder / builder entrypoint / assets `arq_defs` 移行 / guide 更新 / 基本テストを完了
