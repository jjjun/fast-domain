# Issue: arq / invoke リファクタリング — パフォーマンス・セキュリティ・互換残存・共通化・デッドコード棚卸し

## ステータス
- **作成日**: 2026-05-10
- **優先度**: 中
- **複雑度**: 中
- **起点**: `src/fast_domain/arq` と `src/fast_domain/invoke` の調査依頼

## 概要

`src/fast_domain/arq/` と `src/fast_domain/invoke/` を改めて棚卸しした結果、過去 issue（#068, #095, #098, #119）で扱った範囲の外側に残る論点を洗い出した。
カテゴリは下記の 5 つ:

1. **PERF**: パフォーマンス改善余地
2. **SEC**: セキュリティ・情報漏洩のリスク
3. **COMPAT**: 後方互換のために残存している記述
4. **COMMON**: 共通化できるコード
5. **DEAD**: デッドコード・宣言と挙動の不一致

各論点は独立して着手できる。実装順序は PERF / SEC を優先し、COMPAT / DEAD は test の更新とセットで段階適用する想定。

---

## PERF: パフォーマンス改善余地

### PERF-1: `TaskLogManager` がライフサイクルごとに DB セッションを開閉している

- **ファイル**: [src/fast_domain/invoke/manager.py:73-150](../../../src/fast_domain/invoke/manager.py#L73-L150), [manager.py:152-240](../../../src/fast_domain/invoke/manager.py#L152-L240)
- **概要**: `create()` / `update_success()` / `mark_running()` / `update_error()` / `finalize()` の各メソッドが、それぞれ独立に `_get_db_session()` を開く。
  `execute_task_object()` の通常パス（[service.py:208-307](../../../src/fast_domain/invoke/service.py#L208-L307)）では、1 タスクあたり最低でも `create → update_success/update_error → finalize` の 3 回、
  `mark_running` を含めると 4 回のトランザクションが切られる。
- **問題**:
  - トランザクション粒度が細かいため、途中で finalize に失敗するとレコードが「running のまま finalize されない」状態に残りうる（process crash 時など）。
  - tracking が有効な多数の cron / API 実行で、不要な connection acquire が積み上がる。
- **対応方針**:
  - `TaskLogManager` に context-manager 的な `track(task_log_id)` ヘルパを導入し、
    create → mark_running → update → finalize を 1 セッションで完結させる。
  - もしくは `update_success` / `update_error` / `finalize` を内部で `_get_db_session()` を共有できる private API に分離する。

### PERF-2: `enqueue_invoke_task` の `arq_job_id` 反映が独立トランザクションになっている

- **ファイル**: [src/fast_domain/invoke/service.py:181-205](../../../src/fast_domain/invoke/service.py#L181-L205)
- **概要**: `task_log_manager.create(task_name, status=queued)` でトランザクションを 1 回切ったあと、
  enqueue 結果の `job.job_id` を反映するために `with task_log_manager._get_db_session() as session:` をもう 1 回開いている。
- **問題**:
  - 内部メソッド `_get_db_session()` を service レイヤから直接呼んでいるため manager のカプセル化が崩れている。
  - enqueue 失敗時に「TaskLog だけが queued で残って arq_job_id が空」になる。
- **対応方針**:
  - `TaskLogManager.set_arq_job_id(task_log_id, arq_job_id)` を public method として追加する。
  - もしくは `create()` に `arq_job_id` 引数を追加し、enqueue → create の順に切り替える（idempotency が確保できれば）。

### PERF-3: `_load_tasks_from_packages` が `sys.modules` を全走査している

- **ファイル**: [src/fast_domain/invoke/loader.py:122-160](../../../src/fast_domain/invoke/loader.py#L122-L160)
- **概要**: `for package_name in package_names: for module_name in list(sys.modules.keys()):` の二重ループになっている。`sys.modules` には FastAPI / SQLAlchemy / その他依存モジュールが全て載っており、`startswith()` の比較が `len(packages) × len(sys.modules)` 回走る。
- **問題**:
  - `refresh_task_registry()` が CLI から呼ばれるたび、また `list_cron` task や registry rebuild のたびに繰り返される。
  - `import_from_packages()` は内部で imported module 一覧を保持しているはずなので、外部走査は冗長。
- **対応方針**:
  - `import_from_packages()` の戻り値に imported modules を含める拡張を検討する（repom 側）か、
  - `sys.modules` のキー集合をパッケージ名でフィルタする処理を 1 度だけ行い、`startswith` のリストを再利用する。

### PERF-4: `fast_domain.arq.worker` の import 時に worker settings が組み立てられる

- **ファイル**: [src/fast_domain/arq/worker.py:1-7](../../../src/fast_domain/arq/worker.py#L1-L7)
- **概要**: `WorkerSettings = build_worker_settings()` を module top-level で実行している。`build_worker_settings()` は内部で `_ensure_models_loaded_for_arq_worker()` と invoke task discovery を走らせる。
- **問題**:
  - `fast_domain.arq.worker` を import するだけで model load と task discovery の副作用が走るため、テスト・型チェック・補助スクリプトでこの module を import しにくい。
  - 既に `worker_builder.build_worker_settings()` を呼べる API は存在するため、worker entrypoint だけが必要とする副作用を上位に閉じ込められる。
- **対応方針**:
  - `worker.py` は arq worker プロセスの entrypoint だが、import 時実行を `if __name__ == "__main__":` か `WorkerSettings = LazyWorkerSettings()` のようなプロキシに置き換える。
  - もしくは `arq` CLI から指定される module path （`fast_domain.arq.worker.WorkerSettings`）の解決時にのみ build する形に整理する。

---

## SEC: セキュリティ・情報漏洩

### SEC-1: `/tasks/{task_name}/run` の汎用 Exception ハンドラが内部メッセージを返している

- **ファイル**: [src/fast_domain/invoke/api/routes.py:109-113](../../../src/fast_domain/invoke/api/routes.py#L109-L113)
- **概要**:
  ```python
  except Exception as exc:
      raise HTTPException(
          status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
          detail=f"Task execution failed: {str(exc)}",
      )
  ```
  予期しない例外（DB エラー、タスク内 import error など）の `str(exc)` をそのまま admin に返している。
- **問題**:
  - SQL/Redis のエラーメッセージや内部パスが API レスポンスに混入しうる。admin 限定 endpoint だが、ログ・スクリーンショット・ブラウザ拡張経由の漏洩面は残る。
- **対応方針**:
  - `detail` は固定メッセージ（例: `"Task execution failed"`）に変更し、詳細は server log にのみ出力する。
  - `TaskExecutionError` 等の独自例外を service 側で catch して、安全にメッセージを再構築する形に寄せる。

### SEC-2: `update_error` が full traceback を `option_json` に無加工で保存

- **ファイル**: [src/fast_domain/invoke/manager.py:186-212](../../../src/fast_domain/invoke/manager.py#L186-L212)
- **概要**: `traceback.format_exc()` の戻り値を `log.option_json["traceback"]` に書き込んでいる。
- **問題**:
  - traceback には絶対パス・引数の repr・例外メッセージ（場合によっては credentials を含む）が混入しうる。
  - サイズ上限がないため大きな traceback が JSON 列に保存され、`/tasks/logs/{log_id}` で admin に返る。
- **対応方針**:
  - traceback を文字数で truncate する（例: 8KB）。
  - 必要であれば `repr()` 系の機密ワード（`password=`, `Authorization`, `token=`）を redact する utility を導入する。
  - もしくは traceback は server log のみに残し、TaskLog にはエラーメッセージとタイプのみ保存する選択肢を検討する。

---

## COMPAT: 後方互換のために残存している記述

### COMPAT-1: `CachedTaskMetadata` alias がテスト互換のためだけに残っている

- **ファイル**: [src/fast_domain/invoke/registry.py:38-39](../../../src/fast_domain/invoke/registry.py#L38-L39)
- **使用箇所**: production コードからの参照は無く、`tests/unit_tests/invoke/test_registry.py` と `test_invoke_service.py` のみ。
- **対応方針**: テストを `TaskMetadata` に書き換え、alias を削除する。

### COMPAT-2: `CronTaskMetadata = TaskMetadata` の alias

- **ファイル**: [src/fast_domain/invoke/service.py:32-33](../../../src/fast_domain/invoke/service.py#L32-L33)
- **概要**: `# CronTaskMetadata is now an alias for TaskMetadata (arq_cron is an optional field)` というコメントの通り互換 alias。`get_cron_configured_tasks()` の戻り値型注釈に使われている以外、参照はテストのみ。
- **対応方針**: COMPAT-1 と合わせて、テストとコメント・型注釈を `TaskMetadata` に統一する。

### COMPAT-3: `TaskLog.is_running` プロパティと `TaskLogFilterParams.is_running` フィルタが `status` 列と二重表現

- **ファイル**:
  - [src/fast_domain/invoke/models.py:78-93](../../../src/fast_domain/invoke/models.py#L78-L93)
  - [src/fast_domain/invoke/repository.py:23, 130-143](../../../src/fast_domain/invoke/repository.py#L23-L143)
- **概要**: alembic migration `g1b3d5f7a9c2_tasklog_async_execution_fields.py` で DB 列としての `is_running` は削除済み。
  現在は `status in (queued, running)` で判定しているが、レスポンスとフィルタでは互換維持のため `is_running` フィールドが残っている。
- **問題**:
  - `to_dict()` の出力に `is_running` と `status` が両方含まれ、API クライアントがどちらを見るべきか曖昧。
  - フィルタ `?is_running=true` は `?status=running` で代替可能だが、両者で表現する状態が微妙にずれる（queued も含むかどうか）。
- **対応方針**:
  - 短期: `is_running` を deprecated と明示し、guide に `status` フィールドを優先する旨を追記。
  - 中期: 公開 API のメジャーアップデート時に `is_running` を削除する。

---

## COMMON: 共通化できるコード

### COMMON-1: `arq_job` メタデータ取り出しの重複

- **ファイル**: [src/fast_domain/arq/invoke_bridge.py:69-74](../../../src/fast_domain/arq/invoke_bridge.py#L69-L74)
- **概要**: `(getattr(task_obj, "arq_job", None) or {}).get("timeout")` のような取り出しが `register_invoke_task_jobs` で 2 回連続している。`arq_cron` 側は `arq_cron.get(...)` で扱われているため、形式が揃っていない。
- **対応方針**:
  - `_arq_meta(task_obj, key)` ヘルパに寄せる、または task の `arq_job` が常に dict であることを保証する（decorators 側で `_normalize_arq_job` を通すため、`None` か dict のみ）。
  - 1 度 dict を取り出して `meta = task_obj.arq_job or {}` で再利用する形に整理する。

### COMMON-2: `service.py` 側で TaskLog の row 直接更新

- **ファイル**: [src/fast_domain/invoke/service.py:193-199](../../../src/fast_domain/invoke/service.py#L193-L199)
- **概要**: `enqueue_invoke_task` 内で `TaskLogRepository` を直接組み立てて `log.arq_job_id = job.job_id` を行っている。
- **問題**: PERF-2 とも関連。manager の責務を回避して service に DB 操作が漏れている。
- **対応方針**: PERF-2 の `set_arq_job_id` メソッド導入で同時に解決する。

---

## DEAD: デッドコード / 宣言と挙動の不一致

### DEAD-1: `TrackedExecutor.enable_message_logging` が `capture_io` の `tee` 引数として流用されている

- **ファイル**: [src/fast_domain/invoke/executor.py:43-85](../../../src/fast_domain/invoke/executor.py#L43-L85)
- **概要**: `enable_message_logging` は元々「stdout/stderr を TaskLog の `message` 列に記録するか」の意味で導入された flag だが、現状の executor では `capture_io(tee=self.enable_message_logging)` に渡されている。`tee` は「stdout を実際のターミナルにもミラーするか」の意味で、目的が異なる。
- **問題**:
  - flag が False の場合、CLI 出力もキャプチャ buffer のみに行き、ユーザはターミナルで何も見えなくなる。message logging を抑止したいだけのつもりが UX を壊す。
  - `update_success` / `update_error` 側では `enable_message_logging` を独立に判定しており（[manager.py:159](../../../src/fast_domain/invoke/manager.py#L159)）、二重判定。
- **対応方針**:
  - executor に `tee_to_stdout: bool` を追加し、`enable_message_logging` とは独立に扱う。CLI 経路では `tee=True` 固定にし、API 経路は現状の `tee=False` を維持。
  - もしくは「CLI なら常に tee=True」を docstring 化したうえで、`enable_message_logging` は manager 側のみで使う。

### DEAD-2: `fast_domain.arq.__init__` のドキュメント記述と `__all__` の不整合

- **ファイル**: [src/fast_domain/arq/__init__.py:1-35](../../../src/fast_domain/arq/__init__.py#L1-L35)
- **概要**: docstring に `redis_bootstrap_lifespan -> arq_lifespan` の auto-register を書いているが、`redis_bootstrap_lifespan` を import も再エクスポートもしていない。利用者は `from fast_domain.arq.bootstrap import redis_bootstrap_lifespan` を直接書く必要がある。
- **対応方針**:
  - `redis_bootstrap_lifespan` を `__all__` に追加し import するか、docstring から一旦除外して `lifecycle_hooks_guide.md` への参照のみに留める。

### DEAD-3: `_to_bool` ヘルパの局所性

- **ファイル**: [src/fast_domain/arq/tasks/tasks.py:10-11](../../../src/fast_domain/arq/tasks/tasks.py#L10-L11)
- **概要**: `_to_bool` は `worker_start` task でのみ使う極小ヘルパ。重複は今のところ無いが、`fast_domain.config` 側に同様の文字列→bool パーサが存在する可能性があるため棚卸し対象。
- **対応方針**: 重複が見つかれば共通化、なければ現状維持で本 issue の closeout 時に確認のみ。

---

## 実装計画

着手は重要度順に下記の 4 ステージに分ける。

1. **Stage A (SEC)** — SEC-1, SEC-2 を対応。`/tasks/{task_name}/run` の例外メッセージを固定化、traceback の長さ制限と機密情報 redact を追加。
2. **Stage B (PERF)** — PERF-1, PERF-2 を `TaskLogManager` のリファクタリングとして 1 PR にまとめる。PERF-4 は副作用が広いため独立 PR。PERF-3 は repom 側の API 変更を要するため別 issue 化検討。
3. **Stage C (COMPAT / COMMON)** — COMPAT-1〜3 と COMMON-1, COMMON-2 を整理。テスト書き換え + alias 削除。
4. **Stage D (DEAD)** — DEAD-1（executor の flag 整理）、DEAD-2（`__init__` のドキュメント整合性）、DEAD-3 確認。

各ステージごとに guide（`docs/guides/invoke/`, `docs/guides/arq/`）の差分も確認し、必要なら同 PR で更新する。

## 完了基準

- 上記 13 項目の各 finding について、対応・据え置き（理由つき）・別 issue 切り出しのいずれかを記載した完了メモを残す。
- `poetry run pytest tests/unit_tests/invoke tests/unit_tests/arq` がグリーン。
- `docs/guides/invoke/`, `docs/guides/arq/` の記述と最終的なコードが整合。
- 必要であれば runtime E2E（`poetry run e2e all` 相当）を実行し、結果を completed issue に追記。

## 関連ドキュメント

- [docs/guides/invoke/README.md](../../guides/invoke/README.md)
- [docs/guides/arq/README.md](../../guides/arq/README.md)
- [Issue #068: invoke リファクタリング — 後方互換残存・重複記述・パフォーマンス・資料不一致](../completed/068_invoke_refactoring_backward_compat_duplicate_docs.md)
- [Issue #095: Arq リファクタリング - task discovery 二重実行・小規模重複・資料不備](../completed/095_arq_refactoring_duplicate_discovery_and_docs.md)
- [Issue #098: invoke guide 文字化けと互換残存の整理](../completed/098_invoke_docs_mojibake_and_compat_cleanup.md)
- [Issue #119: invoke の `_Tee` ラッパが `isatty()` を持たず TTY 配下でも色が無効化される](../completed/119_invoke_tee_missing_isatty_breaks_color_detection.md)

## 2026-05-10 Work Log

Implemented in this pass:

- SEC-1: `/tasks/{task_name}/run` now returns a fixed `500` detail (`Task execution failed`) for unexpected exceptions and logs the original exception server-side.
- SEC-2: `TaskLogManager.update_error()` now redacts common credential patterns (`Authorization`, `password`, `token`, `secret`, `api_key`) before storing traceback text, and truncates stored traceback data to 8 KiB.
- PERF-2 / COMMON-2: `enqueue_invoke_task` no longer reaches into `TaskLogManager._get_db_session()` from the service layer. `TaskLogManager.set_arq_job_id()` owns the TaskLog update, and enqueue failures now mark the queued TaskLog as error before re-raising.
- COMMON-1: `register_invoke_task_jobs()` now reads `task_obj.arq_job` once and reuses the metadata.

Verified:

```bash
poetry run pytest tests/unit_tests/invoke/test_tasklog_manager.py tests/unit_tests/invoke/test_invoke_service.py tests/unit_tests/arq/test_invoke_bridge.py tests/integration_tests/invoke/test_invoke_routes.py -q
```

Still open:

- PERF-1: wider TaskLogManager session lifecycle consolidation.
- PERF-3: task loader / `sys.modules` scan optimization, likely needs a loader contract decision.
- PERF-4: lazy arq worker settings build / entrypoint compatibility.
- COMPAT-1 / COMPAT-2 / COMPAT-3: alias and `is_running` compatibility cleanup.
- DEAD-1 / DEAD-2 / DEAD-3: executor flag semantics, arq `__init__` export docs, and `_to_bool` review.

## 2026-05-10 Completion Note

Closed after the implemented SEC / PERF-2 / COMMON changes were committed in
`f253846` (`Harden invoke arq task logging`).

Deferred items listed above are intentionally not handled in this issue anymore.
If they become actionable, create focused follow-up issues rather than reopening
this broad inventory issue.
