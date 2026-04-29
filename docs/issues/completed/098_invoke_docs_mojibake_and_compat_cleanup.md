# Issue: invoke guide 文字化けと互換残存の整理

## ステータス

- **作成日**: 2026-04-29
- **優先度**: 中
- **複雑度**: 中
- **起点**: `src/fast_domain/invoke` / `docs/guides/invoke` 調査
- **完了日**: 2026-04-29

## 問題説明

`src/fast_domain/invoke` と `docs/guides/invoke` を確認したところ、#068 / #071 で主要な invoke refactor と API async 化は進んでいる一方で、資料と公開 schema の可読性・現行仕様の説明に不備が残っている。

特に invoke guide の複数ファイルと `src/fast_domain/invoke` の docstring / OpenAPI description に文字化けがあり、現行仕様の入口として使いにくい。加えて、`docs/issue` への旧リンク、完了済み issue を active として参照するリンク、API 実行時の `track=False` の扱いに関する矛盾が残っている。

### DOC-1: invoke guide と schema description に文字化けが残っている

- **ファイル**:
  - `docs/guides/invoke/README.md`
  - `docs/guides/invoke/api.md`
  - `docs/guides/invoke/configuration.md`
  - `docs/guides/invoke/loader.md`
  - `docs/guides/invoke/tracked_task.md`
  - `src/fast_domain/invoke/decorators.py`
  - `src/fast_domain/invoke/config.py`
  - `src/fast_domain/invoke/models.py`
  - `src/fast_domain/invoke/repository.py`
  - `src/fast_domain/invoke/schemas.py`
  - `src/fast_domain/invoke/__init__.py`
- **概要**:
  guide 本文、source docstring、Pydantic `Field(description=...)` の説明文に mojibake が残っている。`schemas.py` の description は OpenAPI に露出するため、利用者向け API docs の品質にも影響する。

### DOC-2: guide の issue リンクが旧パス / 旧ステータスを参照している

- **ファイル**:
  - `docs/guides/invoke/README.md`
  - `docs/guides/invoke/loader.md`
- **概要**:
  `../../issue/...` という旧ディレクトリへのリンクが残っている。現行は `docs/issues/` で管理されているため、相対リンクは `../../issues/...` に更新する必要がある。

  また `docs/guides/invoke/README.md` は Issue #071 を active として参照しているが、#071 はすでに `docs/issues/completed/071_async_task_execution_via_api.md` に移動済み。

### DOC-3: API 実行時の `track=False` の説明が guide 内で矛盾している

- **ファイル**:
  - `docs/guides/invoke/tracked_task.md`
  - `docs/guides/invoke/api.md`
- **概要**:
  現行実装では API sync 実行は監査性のため TaskLog を作る経路になっている一方、`tracked_task.md` の注意書きには「`track=False` のタスクは CLI/API どちらでも TaskLog を作成しない」という説明が残っている。

  `execute_invoke_task()` は API-enabled task に対して `get_task_tracking_settings()` と `TaskLogManager` を使うため、CLI の `should_track` と API の TaskLog 記録条件を分けて説明する必要がある。

### CODE-1: 後方互換 import / alias の扱いが不明確

- **ファイル**:
  - `src/fast_domain/invoke/service.py`
  - `src/fast_domain/invoke/executor.py`
  - `tests/unit_tests/invoke/test_invoke_executor.py`
- **概要**:
  `_get_task_tracking_settings = get_task_tracking_settings` は現在の実装からは直接使われていない。#068 の後方互換整理の名残として残すなら、その意図を明確化する必要がある。

  また `executor.py` は `TaskAlreadyRunningError` を import しており、内部では使っていないが `tests/unit_tests/invoke/test_invoke_executor.py` が `fast_domain.invoke.executor` から import している。互換 export として維持するのか、`fast_domain.invoke.manager` からの import に寄せるのかを判断する必要がある。

### CODE-2: no-pid / no-arq-job の active TaskLog に対する重複実行チェックが弱い

- **ファイル**:
  - `src/fast_domain/invoke/manager.py`
- **概要**:
  `TaskLogManager.create()` は最新 TaskLog が `queued` / `running` の場合に重複実行を防ぐが、`psutil` が利用可能で、かつ既存 log に `pid` も `arq_job_id` もない場合は、どの分岐にも入らず新しい TaskLog を作成できる。

  通常の `create_task_log()` は `pid=os.getpid()` を入れるため頻出条件ではないが、legacy / 手動作成 / 破損データを考えると、active status を信頼してブロックするか、stale として error 化するかの方針を明確にした方がよい。

## 期待される動作

- `docs/guides/invoke` は UTF-8 の日本語文書として読める状態になっている。
- OpenAPI に露出する invoke schema description が文字化けしていない。
- guide 内の issue link は `docs/issues/` の現行パスと active/completed の現行ステータスに一致している。
- CLI tracking と API tracking の違いが guide から読み取れる。
- 後方互換 alias / import は、残すものと削除するものの判断がコードまたはテストから明確になっている。
- active TaskLog の重複実行チェックは pid / arq_job_id 欠落時も明示的な挙動を持つ。

## 実装計画

1. `docs/guides/invoke` の文字化けした文書を、現行実装に合わせて UTF-8 日本語で復旧する。
2. `src/fast_domain/invoke` の docstring / comment / schema description を、公開 API に必要な範囲から優先して復旧する。
3. `docs/guides/invoke/README.md` と `loader.md` の issue link を `docs/issues/` の現行パスへ更新する。
4. API sync / async 実行時の TaskLog 記録条件を `tracked_task.md` と `api.md` で整合させる。
5. `_get_task_tracking_settings` と `executor.TaskAlreadyRunningError` の互換扱いを決め、削除する場合はテスト import を更新し、残す場合は互換 export として明示する。
6. `TaskLogManager.create()` の no-pid / no-arq-job active log 分岐をテストで固定し、必要に応じて block / stale 処理を実装する。

## 完了基準

- [x] `docs/guides/invoke` の主要 guide が文字化けせず読める。
- [x] `src/fast_domain/invoke/schemas.py` の OpenAPI description が文字化けしていない。
- [x] invoke guide の issue link が現行の `docs/issues/` パスを指している。
- [x] `track=False` の CLI/API 差分が guide 上で矛盾していない。
- [x] 後方互換 alias / import の方針が実装または docs で明確になっている。
- [x] no-pid / no-arq-job active TaskLog の重複実行チェックがテストで固定されている。
- [x] invoke 関連 unit / integration test が通る。

## 実装結果

- `docs/guides/invoke/README.md`, `tracked_task.md`, `api.md` で、CLI は `track=True` のみ記録し、API は `enable_tracking=True` なら `track` に関わらず記録する説明へ統一した。
- `docs/guides/invoke/README.md` と `loader.md` の issue link を `docs/issues/` の completed path へ更新した。
- `src/fast_domain/invoke/schemas.py` の `task_log_id` description を現行 API 挙動に合わせ、`TaskExecutionRequest.parameters` は `default_factory=dict` にした。
- 未使用の `_get_task_tracking_settings` alias と `executor.py` の未使用 import を削除し、`TaskAlreadyRunningError` は `manager.py` から import する形へテストを更新した。
- `TaskLogManager.create()` で、active log に `pid` も `arq_job_id` もない場合は明示的に `TaskAlreadyRunningError` を返すようにした。
- 文字化けしていた `tests/unit_tests/invoke/test_invoke_executor.py` の docstring を復旧した。

検証:

- `poetry run python -m pytest tests/unit_tests/invoke tests/integration_tests/invoke --no-cov` -> 138 passed
- `poetry run python -m compileall src/fast_domain/invoke` -> passed

補足:

- `poetry run pytest tests/unit_tests/invoke tests/integration_tests/invoke --no-cov` は Windows の Python shim バージョン確認で失敗したため、同じ Poetry 環境の `python -m pytest` 形式で実行した。

## 関連ドキュメント

- [Invoke Guide](../../guides/invoke/README.md)
- [Invoke API Guide](../../guides/invoke/api.md)
- [Invoke Loader Guide](../../guides/invoke/loader.md)
- [Tracked Task Guide](../../guides/invoke/tracked_task.md)
- [Testing Guide](../../guides/testing/README.md)
- [Issue #068: invoke タスク機能のリファクタリング](../completed/068_invoke_refactoring_backward_compat_duplicate_docs.md)
- [Issue #071: API 経由のタスク非同期実行とステータス通知](../completed/071_async_task_execution_via_api.md)
