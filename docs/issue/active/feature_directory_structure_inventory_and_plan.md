# Issue: feature 配下ディレクトリ構成の棚卸しと整理方針策定

## ステータス
- **作成日**: 2026-03-29
- **優先度**: 中
- **複雑度**: 中

## 問題説明
`src/fast_domain` 配下は feature ごとにディレクトリが分かれているが、feature ごとに共通で持つ責務の配置が揺れている。

現状の主な揺れ:

- task 群は `auth/tasks` `assets/tasks` `info/tasks` `arq/tasks` にある一方で、横断タスクは `src/fast_domain/tasks` に集約されている
- router 群は `auth/routes.py` `info/routes.py` `invoke/routes.py` `files/routers.py` `assets/api/asset_routes.py` のように命名と配置が揺れている
- script/CLI 群は `auth/scripts/create_admin.py` のように feature 配下へ寄ったものと、`src/fast_domain/scripts/asset_runtime_check.py` のように root に残っているものが混在している

この状態だと、feature 配下を見たときに「その feature が task を持つか」「HTTP router を持つか」「Invoke 外の運用 CLI を持つか」が直感的に分かりにくい。

また、`tasks` feature は feature declaration 上で `fast_domain.tasks` を task package として持っており、`src/fast_domain/tasks` は単なる雑多な置き場ではなく、公開 task package として解決対象になっている。一方で `task_logs.py` は `invoke` 基盤の責務に近く、root `tasks` に残すべきかは別途切り分けが必要である。

## 現状棚卸し

### feature declaration / 自動解決

`docs/guides/feature/feature_declaration_guide.md` と現行実装では、次が自動解決の基本単位になっている。

- router: `config.get_router_paths()`
- task package: `config.get_task_packages()`
- model location: `config.get_model_locations()`

標準 declaration:

- `auth` -> router: `fast_domain.auth`, tasks: `fast_domain.auth.tasks`
- `tasks` -> router: `fast_domain.invoke`, tasks: `fast_domain.tasks`
- `arq` -> tasks: `fast_domain.arq.tasks`
- `assets` -> router/task/model は config 由来
- `info` -> router は config 由来、tasks は `fast_domain.info.tasks`

つまり `src/fast_domain/tasks` は「Invoke 基盤にぶら下がる fast-domain 標準 task 群」であり、feature 個別 task とは別の整理軸を持っている。

### 実ディレクトリの現状

feature 配下で task を持つもの:

- `src/fast_domain/auth/tasks`
- `src/fast_domain/assets/tasks`
- `src/fast_domain/info/tasks`
- `src/fast_domain/arq/tasks`

feature 配下で script/CLI を持つもの:

- `src/fast_domain/auth/scripts`

root 配下の横断 task/script:

- `src/fast_domain/tasks/clean.py`
- `src/fast_domain/tasks/task_logs.py`
- `src/fast_domain/tasks/repom/postgres.py`
- `src/fast_domain/tasks/repom/redis.py`
- `src/fast_domain/tasks/arq_defs.py`
- `src/fast_domain/scripts/asset_runtime_check.py`

router 配置の現状:

- `src/fast_domain/auth/routes.py`
- `src/fast_domain/info/routes.py`
- `src/fast_domain/invoke/routes.py`
- `src/fast_domain/files/routers.py`
- `src/fast_domain/assets/api/asset_routes.py`

### 各配置の責務

`src/fast_domain/tasks`

- `clean.py`: 開発補助の横断 cleanup task
- `task_logs.py`: invoke 基盤の TaskLog retention cleanup
- `repom/`: Postgres/Redis など基盤寄りの運用 task
- `arq_defs.py`: root task package に対する Arq cron bridge

`src/fast_domain/scripts`

- `asset_runtime_check.py`: pytest 代替ではない standalone runtime helper
- assets 機能に密接だが、通常 app 設定とは別の standalone hook 前提で動く
- completed issue #033 の経緯上、feature task ではなく運用補助 CLI として設計されている

feature 配下の script/task 連携:

- `auth/scripts/create_admin.py` を `auth/tasks/auth.py` が呼び出す
- `info/cli.py` を `info/tasks/fast_domain.py` が呼び出す
- `assets/tasks/assets.py` は feature の業務 task と cron task を内包する

このため、`scripts` は「feature task の実処理を切り出した CLI/helper」と「standalone 運用補助 CLI」が混在しうる概念になっている。

## 期待される動作

- feature 配下を見れば、task/router/script の有無が命名規則だけで判断できる
- `src/fast_domain/tasks` は root に残すなら残すで、何を置く場所かが明文化されている
- `src/fast_domain/scripts` は root に残すなら残すで、feature 配下 `scripts` と責務境界が明確になっている
- feature declaration の router/task package 解決規則と、実ディレクトリ構成の規約が矛盾しない
- 将来機能追加時に「とりあえず root tasks/scripts に置く」判断を防げる

## 整理方針のたたき台

### 1. feature 配下の共通ディレクトリ規約を先に固定する

候補:

- task 群: `tasks/`
- HTTP 公開群: `api/`

現時点の合意:

- feature の公開/通常処理は `tasks/`
- feature の API は `api/`

このため、現状の `routes.py` / `routers.py` / `api/asset_routes.py` の混在は、`api/` へ寄せる前提で棚卸しする。

### 2. root `src/fast_domain/tasks` は維持しつつ、`invoke` 責務だけを切り出す

現状から見ると、root `tasks` は feature task の代替ではなく、次のような横断責務の置き場として扱うのが自然。

- invoke 基盤運用
- 開発/保守用 cleanup
- repom / Redis / Postgres など外部基盤操作
- root task package 単位で必要な Arq bridge

ただし `src/fast_domain/tasks/task_logs.py` は `TaskLog` cleanup であり、責務としては `invoke` に寄せる方が自然である。

したがってこの issue では、root `tasks` 全体を大きく再定義するよりも、まず次を優先する。

- root `tasks` は当面維持する
- `task_logs.py` は `invoke` 配下 task として移設候補にする
- 移設後の feature declaration / arq cron bridge / import 影響を確認する

### 3. root `src/fast_domain/scripts` は廃止前提で、feature 配下 `manual_tests/` へ移す

現状 root に残っているのは `asset_runtime_check.py` のみで、これは completed issue #033 の経緯上、

- feature の通常 task package には乗せない
- standalone hook / bootstrap を伴う
- 運用検証用 CLI として直接実行する

という性質を持つが、`script` は `task` と概念が重なりやすいため、root `scripts` は廃止前提とする。

この issue では次を扱う。

- root `scripts` の新規追加は止める
- `asset_runtime_check.py` は assets 配下の `manual_tests/` へ移す前提で扱う

### 4. assets runtime helper の置き場所は assets 配下へ寄せる

`asset_runtime_check.py` は assets 固有だが standalone 性が強い。
そのため root に残すのではなく、assets 配下の `manual_tests/` へ移す前提で整理する。

想定配置:

- `src/fast_domain/assets/manual_tests/asset_runtime_check.py`

`manual_tests/` に置くものの条件:

- `tasks/` とは別ディレクトリにする
- 手動実行で使う検証 CLI / helper であること
- pytest などの自動 test コードではないこと
- standalone hook / bootstrap を伴う検証 CLI を置けること

## 実装計画
1. `src/fast_domain` 配下の feature/task/api 配置ルールを文章化する
2. router 配置の現状 (`routes.py` / `routers.py` / `api/asset_routes.py`) を `api/` 基準で棚卸しする
3. `src/fast_domain/tasks/task_logs.py` を `invoke` 配下 task へ移す場合の影響を整理する
4. root `src/fast_domain/scripts` 廃止方針と、assets/manual_tests への移設条件を整理する
5. 命名・配置規約に沿って、影響が小さい箇所から段階移行する
6. feature declaration / config_hook / console entry point / import パス互換の確認項目を整理する

## 完了基準

- `src/fast_domain/tasks` の維持方針と `task_logs.py` の `invoke` 移設方針が整理されている
- feature 配下で task/api をどこへ置くかの規約が決まっている
- root `scripts` 廃止方針と、`manual_tests/` へ移す対象・条件が整理されている
- 移行対象ファイル一覧と、互換維持が必要な import / entry point が洗い出されている
- 少なくとも第1段階の移行順序が決まっている

## 関連ドキュメント

- [docs/guides/README.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/README.md)
- [docs/guides/feature/README.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/feature/README.md)
- [docs/guides/feature/feature_declaration_guide.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/feature/feature_declaration_guide.md)
- [docs/guides/invoke/README.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/invoke/README.md)
- [docs/issue/completed/033_standalone_runtime_check_and_sqlite_bootstrap.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/issue/completed/033_standalone_runtime_check_and_sqlite_bootstrap.md)
- [docs/issue/completed/036_runtime_info_foundation.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/issue/completed/036_runtime_info_foundation.md)
- [docs/issue/completed/038_auth_create_admin_task_relocation.md](/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/issue/completed/038_auth_create_admin_task_relocation.md)
