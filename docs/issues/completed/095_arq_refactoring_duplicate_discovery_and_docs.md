# Issue: Arq リファクタリング - task discovery 二重実行・小規模重複・資料不備

## ステータス

- **作成日**: 2026-04-29
- **優先度**: 中
- **複雑度**: 中
- **起点**: `src/fast_domain/arq` / `docs/guides/arq` 調査
- **完了日**: 2026-04-29

## 問題説明

`src/fast_domain/arq` と `docs/guides/arq` を確認したところ、現行実装は guide の大枠と整合している一方で、worker build 経路に不要な重複処理と小さな整理余地が残っている。

### PERF-1: worker build 時に invoke task discovery が二重実行される

- **ファイル**:
  - `src/fast_domain/arq/worker_builder.py`
  - `src/fast_domain/arq/invoke_bridge.py`
- **概要**:
  `build_registry()` は同じ `resolved_task_package_names` を使って `register_invoke_task_crons()` と `register_invoke_task_jobs()` を連続で呼ぶ。
  しかし両関数は `tasks` が渡されない場合、それぞれ `list_tasks_from_packages(list(package_names))` を実行する。

現状の流れ:

```python
register_invoke_task_crons(registry, package_names=resolved_task_package_names)
register_invoke_task_jobs(registry, package_names=resolved_task_package_names)
```

各 bridge 側:

```python
if tasks is None:
    tasks = list_tasks_from_packages(list(package_names))
```

このため、worker build ごとに task package import / `sys.modules` 走査 / invoke collection 構築が 2 回走る。
Arq worker 起動時だけの処理ではあるが、consumer project 側の task package が増えるほど起動遅延や import side effect の再評価リスクが大きくなる。

### DUP-1: invoke bridge の task 解決前処理が重複している

- **ファイル**: `src/fast_domain/arq/invoke_bridge.py`
- **概要**:
  `register_invoke_task_jobs()` と `register_invoke_task_crons()` は、`package_names` / `tasks` の検証と `list_tasks_from_packages()` 呼び出しを同じ形で持っている。
  PERF-1 の対応と合わせて、`tasks` を 1 回だけ解決する helper に寄せると責務が明確になる。

### DUP-2: Arq function 化 helper が job / cron でほぼ同一

- **ファイル**: `src/fast_domain/arq/worker_builder.py`
- **概要**:
  `_build_job_function()` と `_build_job_function_from_cron()` は、入力 dataclass の型が違うだけで `arq_func(...)` に渡すフィールドは同じ。
  `JobDefinition` / `CronDefinition` が同じ `func`, `name`, `timeout`, `max_tries` を持つため、共通 helper に寄せられる。

### CODE-1: Redis bootstrap の timeout wrapper が読み取りにくい

- **ファイル**: `src/fast_domain/arq/bootstrap.py`
- **概要**:
  `_start_redis_manager()` は `manager.wait_for_service` を差し替え、`DockerManager.start()` 内部から呼ばれる readiness timeout を `config.arq.redis_docker_start_timeout` に固定している。
  ただし wrapper は `max_retries` 引数を受ける形になっている一方で、その引数を使わず常に `readiness_timeout` を渡す。

```python
def wait_for_service_with_timeout(max_retries: int = readiness_timeout):
    return original_wait_for_service(max_retries=readiness_timeout)
```

挙動自体はテストで固定されているが、引数が死んでいるように見え、repom 側 API との境界も分かりにくい。

### DOC-1: registry guide の手順番号が欠番になっている

- **ファイル**: `docs/guides/arq/arq_registry_and_defs.md`
- **概要**:
  「全体の流れ」が `1, 2, 3, 5, 6` になっており、手順 4 が欠けている。
  内容上は単なる番号ミスだが、worker build の処理順を説明する節なので修正したい。

### DOC-2: Arq guide の関連テスト一覧に現行テストが一部載っていない

- **ファイル**: `docs/guides/arq/arq_integration.md`
- **概要**:
  関連テスト一覧に `tests/integration_tests/arq/test_worker_builder_model_preload.py` が載っていない。
  worker build 前に `load_models(context="arq_worker")` を行う契約は Arq worker の重要な統合仕様なので、資料側にも載せる。

## 期待される動作

- worker build で invoke task package の discovery は 1 回だけ行い、その結果を cron / on-demand job 登録の両方に使う
- `register_invoke_task_crons()` / `register_invoke_task_jobs()` は既存の直接利用 API として後方互換を保つ
- job / cron の Arq function 化で重複を減らし、フィールド追加時に片方だけ更新されるリスクを下げる
- Redis bootstrap の timeout wrapper は、なぜ差し替えが必要か、またはどの引数を使うかがコードから読み取れる
- Arq guide の手順番号と関連テスト一覧が現行実装と一致する

## 実装計画

1. `build_registry()` で `resolved_task_package_names` から task 一覧を一度だけ取得する
2. `register_invoke_task_crons()` と `register_invoke_task_jobs()` には `tasks=resolved_tasks` を渡す
3. `invoke_bridge.py` に task 解決 helper を追加するか、重複した preamble を最小限に整理する
4. `worker_builder.py` の `_build_job_function()` / `_build_job_function_from_cron()` を共通化する
5. `_start_redis_manager()` の wrapper を、引数を使わない形に整理するか、repom 側 API 境界のコメントを追加する
6. `docs/guides/arq/arq_registry_and_defs.md` の手順番号を直す
7. `docs/guides/arq/arq_integration.md` の関連テスト一覧に `tests/integration_tests/arq/test_worker_builder_model_preload.py` を追加する
8. 関連 unit test を更新し、task discovery が 1 回だけ呼ばれることを固定する

## 完了基準

- [x] `build_registry()` の通常経路で `list_tasks_from_packages()` が 1 回だけ呼ばれる
- [x] cron 登録と on-demand job 登録の既存挙動が変わらない
- [x] `tests/unit_tests/arq/test_worker_builder.py` / `tests/unit_tests/arq/test_invoke_bridge.py` が更新されている
- [x] Redis bootstrap timeout の挙動が既存テストまたは更新後テストで固定されている
- [x] Arq guide の手順番号と関連テスト一覧が現行実装と一致している
- [x] `poetry run pytest tests/unit_tests/arq tests/unit_tests/tasks/test_arq_tasks.py tests/integration_tests/arq tests/integration_tests/invoke/test_arq_cron_bridge.py -q` が通る

## 実装結果

- `build_registry()` が invoke task 一覧を一度だけ解決し、その同じ結果を cron 登録と on-demand job 登録へ渡すようにした
- `invoke_bridge.py` に `resolve_invoke_tasks()` を追加し、直接利用 API の `package_names` / `tasks` 互換は維持した
- `worker_builder.py` の job / cron function 化 helper を `_build_arq_function()` に共通化した
- Redis bootstrap の readiness timeout wrapper から未使用引数を外し、設定値を渡す意図を明確にした
- Arq registry guide の手順番号と Arq integration guide の関連テスト一覧を更新した

検証:

- `poetry run pytest tests/unit_tests/arq/test_worker_builder.py tests/unit_tests/arq/test_invoke_bridge.py tests/unit_tests/arq/test_bootstrap.py -q` -> 21 passed
- `poetry run pytest tests/unit_tests/arq tests/unit_tests/tasks/test_arq_tasks.py tests/integration_tests/arq tests/integration_tests/invoke/test_arq_cron_bridge.py -q` -> 42 passed

## 関連ドキュメント

- [Arq Guide](../../guides/arq/README.md)
- [Arq Integration](../../guides/arq/arq_integration.md)
- [Arq Registry / arq_defs Guide](../../guides/arq/arq_registry_and_defs.md)
- [Redis Docker](../../guides/arq/redis_docker.md)
- [Issue #055: worker 関連の実装・資料・テストの棚卸しと refactor 論点整理](../completed/055_worker_related_refactor_inventory_and_alignment.md)
- [Issue #079: Invoke-Arq on-demand timeout metadata と TaskLog 終端状態保護](../completed/079_invoke_arq_on_demand_timeout_and_tasklog_finalization.md)
