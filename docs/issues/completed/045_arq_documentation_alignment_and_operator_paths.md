# Issue #045: arq 資料の運用導線と現行実装の整合性確認

## ステータス
- **作成日**: 2026-03-29
- **完了日**: 2026-03-29
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed

## 問題説明

`arq` 関連の guide / issue を確認したところ、現行実装と一致していない運用導線が残っている。

主な乖離:

1. Redis Docker 操作コマンドの名前
- guide では `poetry run invoke redis.generate/start/stop/remove` を案内している
- 現行実装で公開されている task は `repom.redis.generate/start/stop/remove`
- 実装: `src/fast_domain/tasks/repom/redis.py`
- 該当 guide: `docs/guides/arq/redis_docker.md`

2. active issue 内の worker task 名
- `docs/issues/active/028_invoke_arq_integration.md` のメモでは `arq.worker-start*` 実装済みと書かれている
- 現行の canonical task 名は `tasks.worker-start` / `tasks.worker-start-no-cron`
- これは completed issue #039 の整理結果とも不一致

3. arq guide の主導線が実装中心になっていない
- `docs/guides/arq/arq_integration.md` は一般的な `get_redis_pool()` 利用例が中心
- 現在のプロジェクトでは `assets.tasks.arq_worker.WorkerSettings`、`tasks.worker-start*`、`FAST_DOMAIN_ARQ_*` 環境変数オーバーライドが実運用の中心
- consumer / contributor が最初に辿るべき導線が guide 上で弱い

## 期待される動作

- `arq` 関連資料は、現行実装で実際に使う task 名と worker 起動導線を正準として記述する
- guide と active/completed issue の記述が同じ運用前提を指す
- 汎用説明と、このリポジトリ固有の運用導線が分離されていて読み順が明確である

## 実装計画

1. `docs/guides/arq/README.md` を入口として再整理し、読む順序を明示する
2. `docs/guides/arq/redis_docker.md` の invoke コマンドを `repom.redis.*` に更新する
3. `docs/guides/arq/arq_integration.md` を現行運用中心に再構成する
4. `docs/issues/active/028_invoke_arq_integration.md` の task 名表記を現行 canonical 名へ揃える
5. 必要なら completed issue への参照を追加し、過去整理との接続を明示する

## 完了基準

- `docs/guides/arq/redis_docker.md` に古い `invoke redis.*` 表記が残っていない
- `docs/guides/arq/arq_integration.md` が `tasks.worker-start*` と `assets.tasks.arq_worker.WorkerSettings` を正準導線として説明している
- `docs/issues/active/028_invoke_arq_integration.md` の task 名が現行実装と一致している
- arq guide 群の入口から、Redis 起動、worker 起動、cron 有効化の読み順が追える

## 関連ドキュメント

- `docs/guides/README.md`
- `docs/guides/arq/README.md`
- `docs/guides/arq/arq_integration.md`
- `docs/guides/arq/redis_docker.md`
- `docs/issues/active/028_invoke_arq_integration.md`
- `docs/issues/completed/039_invoke_arq_task_duplicate_discovery.md`

## 関連ファイル

- `src/fast_domain/tasks/repom/redis.py`
- `src/fast_domain/arq/tasks/tasks.py`
- `src/fast_domain/assets/tasks/arq_worker.py`

## 調査メモ

- `docs/guides/arq/redis_docker.md:45`, `docs/guides/arq/redis_docker.md:56`, `docs/guides/arq/redis_docker.md:59`, `docs/guides/arq/redis_docker.md:62` は `invoke redis.*` を案内している
- Redis task の実装は `src/fast_domain/tasks/repom/redis.py:5-30` にあり、task 名は `repom.redis.*` になる
- worker task 実装は `src/fast_domain/arq/tasks/tasks.py:13-42`
- `docs/issues/active/028_invoke_arq_integration.md:180` の `arq.worker-start*` 表記は現行実装と一致しない
