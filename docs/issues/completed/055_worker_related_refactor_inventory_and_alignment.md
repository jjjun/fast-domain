# Issue #055: worker 関連の実装・資料・テストの棚卸しと refactor 論点整理

## ステータス
- 作成日: 2026-03-30
- 完了日: 2026-03-30
- 優先度: 中
- 複雑度: 中
- 状態: Completed
- 最終更新: 2026-03-30

## 背景

`fast-domain` では直近で、Arq worker 登録、`@task(..., arq_cron=...)` による cron 登録、
worker 起動導線、Redis bootstrap 周りに複数の修正が入った。

現行の機能自体はおおむね揃っているが、実装・資料・テストの各層に
次のような「今後の refactor を進めにくくするノイズ」が残っている。

- worker build と cron auto registration の責務境界がコード上では暗黙
- guide が複数ファイルにまたがって似た説明を繰り返している
- 旧コマンド名や旧運用前提が一部テストに残っている
- unit / integration の置き場と中身が一致していないテストがある
- 同じ仕様を複数のテストが別の層で重複確認している

この issue は、worker 関連 refactor の着手前に
「どこを整理対象にするか」を合意するための棚卸し issue とする。

## 目的

- worker 関連の実装責務を明確にする
- guide の正準導線と詳細説明の重複を整理する
- worker 関連テストを testing guide に沿った粒度へ再配置する
- 互換性や過去経緯のために残っている不要記述を洗い出す
- 次段の修正 issue を切れる粒度まで論点を分解する

## 調査サマリ

### 1. 実装

- `build_registry()` は `module_names` と `task_package_names` の組み合わせで挙動が変わるが、
  この分岐は guide から読み取りにくい
- 特に `module_names` だけを明示し `task_package_names=None` のまま呼ぶと、
  `config.get_arq_task_packages()` にはフォールバックせず cron auto registration を止める
- `get_arq_task_packages()` は現状 `get_task_packages()` の単純委譲で、
  worker 側の cron 解決が invoke task discovery に強く結合している
- 現行ではその coupling を UX として許容しているが、
  「意図的な設計」なのか「暫定実装」なのかを今のコードだけでは読み取りにくい

### 2. 資料

- `docs/guides/arq/README.md`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/arq/arq_registry_and_defs.md`

上の 3 文書で、次の説明が重複している。

- worker 起動導線
- `fast_domain.arq.worker.WorkerSettings` が正準であること
- assets で job と task cron を分ける考え方
- consumer project で `config.tasks.task_packages` と `config.arq.definition_packages` をどう使うか

README が導線だけでなく実装説明まで持っており、
`arq_integration.md` と `arq_registry_and_defs.md` の責務境界もやや曖昧になっている。

### 3. テスト

- `tests/unit_tests/arq/test_worker_builder.py` と
  `tests/unit_tests/assets/test_arq_worker.py` に
  worker build 結果の重複検証がある
- `tests/integration_tests/test_arq_pool_creation.py` は
  実質的には config assertion 群で、integration test の性格が薄い
- `tests/integration_tests/test_arq_integration.py` は
  実 Redis を使うケースと mock ベースの unit 寄りケースが混在している
- `tests/integration_tests/test_arq_redis_lifecycle.py` は
  全体が skip されており、しかも `invoke redis.*` という旧コマンド名を前提にしている

## 主な論点

### 論点 A: `build_registry()` の公開契約が曖昧

`src/fast_domain/arq/worker_builder.py` では、
引数の与え方で cron auto registration の有無が変わる。

- default call:
  - `config.get_arq_definition_packages()`
  - `config.get_arq_task_packages()`
  を両方使う
- `module_names` のみ明示:
  - definition modules だけを使い
  - task cron auto registration は暗黙に無効化される

この挙動はテスト都合では使いやすい一方、
builder API としては直感的でない。

検討事項:

1. この非対称挙動を意図仕様として guide に明記するか
2. `None` と空リストの意味を整理して API を明確化するか
3. test helper と production API を分離するか

### 論点 B: worker cron 解決と invoke task discovery の coupling を明文化する必要がある

`src/fast_domain/config.py` の `get_arq_task_packages()` は
現状 `get_task_packages()` の単純委譲である。

これは Issue #053 / #054 の意図と整合するが、
今のコードだけでは「将来的に独立させる余地を残した alias」なのか
「恒久的に同一でよい設計」なのかが分かりにくい。

検討事項:

1. 現状の coupling を正式仕様として guide に固定する
2. それとも worker 用 package 解決を将来分離する前提で、今のうちに責務コメントや test 名を整理する

### 論点 C: guide の重複を減らし、正準文書を 1 つずつに絞る必要がある

現状は 3 つの guide に似た説明が分散し、
変更時に複数箇所の同時更新が必要になっている。

整理候補:

1. `docs/guides/arq/README.md`
   - 導線と読み順だけに絞る
2. `docs/guides/arq/arq_integration.md`
   - 運用導線、起動、lifespan、Redis、実行面の正準説明に寄せる
3. `docs/guides/arq/arq_registry_and_defs.md`
   - `register_arq(registry)`、`arq_defs.py`、consumer project 拡張点に限定する

### 論点 D: worker 関連テストの配置と責務を整理する必要がある

`docs/guides/testing/README.md` の観点で見ると、
現状の worker 関連テストには次のズレがある。

1. unit で十分なものが integration 側に残っている
2. 同じ契約を assets 側と arq 側で重複確認している
3. skip 前提の古い Redis lifecycle テストが残っている

整理候補:

1. `tests/unit_tests/arq/`
   - registry / builder / invoke bridge / worker-start task の純粋ロジック
2. `tests/integration_tests/arq/`
   - 実 DB / 実 task package 読み込み / lifespan 合成など、統合契約だけ
3. `tests/integration_tests/assets/`
   - assets feature 固有の contract のみ

### 論点 E: 互換性由来の不要記述がテストに残っている

`tests/integration_tests/test_arq_redis_lifecycle.py` では、
現在の guide と異なる旧コマンド名がそのまま残っている。

- 現行 guide:
  - `repom.redis.generate`
  - `repom.redis.start`
  - `repom.redis.stop`
  - `repom.redis.remove`
- 旧記述:
  - `redis.generate`
  - `redis.start`
  - `redis.stop`
  - `redis.remove`

これは worker 運用の現行導線を誤読させるため、
互換維持ではなく削除または現行系への置換対象と考える。

## 改善候補

### 実装

1. `build_registry()` の引数契約を明文化する
2. `module_names` / `task_package_names` の override ルールを簡潔にする
3. `get_arq_task_packages()` の意図をコメント・guide・test 名で明示する
4. 必要なら worker build 用の test helper を別関数化する

### 資料

1. Arq README を index に寄せる
2. worker build と extension point の説明を `arq_registry_and_defs.md` に集約する
3. 運用導線と Redis bootstrap を `arq_integration.md` / `redis_docker.md` に寄せる
4. worker 関連のテスト導線を Arq guide か Testing guide に追記する

### テスト

1. `tests/integration_tests/test_arq_pool_creation.py` の再分類または統合
2. `tests/integration_tests/test_arq_integration.py` の unit / integration 分離
3. `tests/unit_tests/assets/test_arq_worker.py` の重複整理
4. `tests/integration_tests/test_arq_redis_lifecycle.py` の削除または現行導線への全面更新

## 実装フェーズ

### Phase 1: stale / 重複の大きいテスト整理

- [x] `tests/integration_tests/test_arq_redis_lifecycle.py` の扱いを決める
- [x] 旧 `redis.*` コマンド前提の記述を除去する
- [x] `tests/unit_tests/assets/test_arq_worker.py` の builder 契約重複を減らす
- [x] worker 関連テストの責務境界を最小限そろえる

完了条件:

- 現行導線を誤読させる stale テストが消えている
- assets 側 test が feature 固有契約中心になっている

### Phase 2: guide の責務分離

- [x] `docs/guides/arq/README.md` を index 寄りに整理する
- [x] `docs/guides/arq/arq_integration.md` を運用・起動・lifespan 中心に整理する
- [x] `docs/guides/arq/arq_registry_and_defs.md` を worker build / 拡張点中心に整理する
- [x] 必要なら testing guide への参照を追加する

完了条件:

- Arq guide 3 本の役割が重ならず説明できる
- worker 起動、extension point、Redis 運用の正準文書が 1 つずつ決まっている

### Phase 3: worker builder 契約の明文化

- [x] `build_registry()` の override ルールをコードと test で明確化する
- [x] `module_names` / `task_package_names` の `None` と空リストの意味を整理する
- [x] `get_arq_task_packages()` の意図をコードコメントまたは guide に反映する
- [x] 必要なら test helper と production API の責務を分ける

完了条件:

- builder API の挙動を issue を見ずにコードと test から理解できる
- worker cron 解決と invoke task discovery の coupling が意図仕様として読める

### Phase 4: 残テスト整理と仕上げ

- [x] `tests/integration_tests/test_arq_pool_creation.py` の再分類または統合を行う
- [x] `tests/integration_tests/test_arq_integration.py` の unit / integration 混在を解消する
- [x] 変更後の guide / tests / 実装の整合性を最終確認する
- [x] issue を completed へ移せる状態にする

完了条件:

- worker 関連テストの置き場と中身が testing guide と整合する
- 実装・資料・テストの説明が同じ解決モデルを向いている

## 完了基準

- worker 関連 refactor の対象範囲が実装・資料・テストの 3 軸で合意できる
- stale な互換記述と現行仕様の説明が区別されている
- 次段で切るべき修正 issue を 2 から 4 本程度に分解できる
- guide と test の責務境界が、調査メモではなく issue 本文だけで追える

## 関連ドキュメント

- `docs/guides/arq/README.md`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/arq/arq_registry_and_defs.md`
- `docs/guides/arq/redis_docker.md`
- `docs/guides/testing/README.md`
- `docs/issues/completed/045_arq_documentation_alignment_and_operator_paths.md`
- `docs/issues/completed/049_arq_worker_registry_for_feature_composition.md`
- `docs/issues/completed/053_arq_definition_module_probe_should_not_import_parent_task_package.md`
- `docs/issues/completed/054_auto_register_invoke_arq_cron_without_arq_defs.md`

## 関連ファイル

- `src/fast_domain/config.py`
- `src/fast_domain/arq/worker_builder.py`
- `src/fast_domain/arq/invoke_bridge.py`
- `src/fast_domain/arq/tasks/tasks.py`
- `tests/unit_tests/arq/test_worker_builder.py`
- `tests/unit_tests/arq/test_invoke_bridge.py`
- `tests/unit_tests/assets/test_arq_worker.py`
- `tests/integration_tests/test_arq_integration.py`
- `tests/integration_tests/arq/test_worker_builder_model_preload.py`
- `tests/integration_tests/assets/test_arq_worker_cron_settings.py`
- `tests/integration_tests/invoke/test_arq_cron_bridge.py`

## 実施メモ

### 2026-03-30 Phase 1

- `tests/integration_tests/test_arq_redis_lifecycle.py` を削除
  - 全件 skip のまま旧 `redis.*` コマンド名を保持しており、現行 guide と衝突していたため
- `tests/unit_tests/assets/test_arq_worker.py` を整理
  - builder 全体の契約確認を削り、assets 側は `register_arq(registry)` と `arq_cron` metadata の確認に寄せた
- 以下を対象にテスト確認済み
  - `tests/unit_tests/assets/test_arq_worker.py`
  - `tests/unit_tests/arq/test_worker_builder.py`
  - `tests/integration_tests/assets/test_arq_worker_cron_settings.py`

### 2026-03-30 Phase 2

- `docs/guides/arq/README.md` を入口専用に整理
  - 読み順と各 guide の責務だけを残した
- `docs/guides/arq/arq_integration.md` を運用・起動・実行面の guide として整理
  - `register_arq(registry)` や拡張方法の詳細は registry guide に寄せた
- `docs/guides/arq/arq_registry_and_defs.md` を worker build / 拡張点中心に整理
  - invoke cron package 解決が `get_task_packages()` と連動する現行仕様もここで明示した
- Arq guide から Testing Guide への参照を追加

### 2026-03-30 Phase 3

- `src/fast_domain/arq/worker_builder.py` に `build_registry()` の override semantics を追記
  - `module_names=None` と明示 override の意味
  - `task_package_names=None` と明示 override の意味
- `tests/unit_tests/arq/test_worker_builder.py` に
  - explicit `module_names` 指定時は default task package 解決を使わないことを固定する test を追加
- `src/fast_domain/config.py` に `get_arq_task_packages()` の意図を追記
  - 現行 worker が invoke task package 解決と連動する設計であることをコード上でも読めるようにした
- production API と test helper の分離は追加しない判断にした
  - 現状は docstring と unit test で契約が読め、責務分離のための追加 helper は不要と判断した

### 2026-03-30 Phase 4

- `tests/integration_tests/test_arq_pool_creation.py` を削除
  - 内容が config assertion 中心で、`tests/unit_tests/test_arq_config_integration.py` に吸収可能だったため
- `tests/unit_tests/test_arq_config_integration.py` に `ArqConfig` default test を追加
- `tests/integration_tests/test_arq_integration.py` を real Redis 専用 integration test に整理
  - mock ベースの dependency / lifespan / lifecycle test は既存 unit test に責務を寄せた
- 以下を対象にテスト確認済み
  - `tests/unit_tests/test_arq_config_integration.py`
  - `tests/unit_tests/arq/test_dependencies.py`
  - `tests/unit_tests/arq/test_lifespan.py`
  - `tests/unit_tests/test_lifecycle_hooks.py`
  - `tests/integration_tests/test_arq_integration.py`
- worker 関連の広めの回帰確認も実施済み
  - `tests/unit_tests/arq`
  - `tests/unit_tests/assets/test_arq_worker.py`
  - `tests/unit_tests/test_arq_config_integration.py`
  - `tests/unit_tests/test_lifecycle_hooks.py`
  - `tests/integration_tests/arq`
  - `tests/integration_tests/assets`
  - `tests/integration_tests/invoke`
  - `tests/integration_tests/test_arq_integration.py`

## 調査メモ

- `src/fast_domain/arq/worker_builder.py`
  - `module_names is not None` かつ `task_package_names is None` の場合、
    task package 解決を `[]` に落として cron auto registration を止めている
- `tests/unit_tests/arq/test_worker_builder.py`
  - worker builder の中核契約を確認している
- `tests/unit_tests/assets/test_arq_worker.py`
  - assets 固有契約に加えて builder 契約まで重複確認している
- `tests/integration_tests/test_arq_pool_creation.py`
- `tests/integration_tests/test_arq_integration.py`
  - real Redis を使う integration test に整理済み
- `tests/integration_tests/test_arq_redis_lifecycle.py`
  - 全体 skip のまま旧 `redis.*` コマンド名を保持している
