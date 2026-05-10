# Issue: files / endpoints リファクタリング — パフォーマンス・セキュリティ・互換残存・共通化・デッドコード棚卸し

## ステータス
- **作成日**: 2026-05-10
- **優先度**: 中
- **複雑度**: 中
- **起点**: `src/fast_domain/files` と `src/fast_domain/endpoints` の調査依頼

## 概要

`src/fast_domain/files/` と `src/fast_domain/endpoints/` を棚卸しした結果、過去 issue（#032, #056, #067, #088, #090, #102）で扱った範囲の外側に残る論点が確認できた。
カテゴリは下記の 5 つ:

1. **PERF**: パフォーマンス改善余地
2. **SEC**: セキュリティ・パストラバーサル等
3. **COMPAT**: 後方互換のために残存している記述
4. **COMMON**: 共通化できるコード
5. **DEAD**: デッドコード

各論点は独立して着手可能。

---

## PERF: パフォーマンス改善余地

### PERF-1: `list_endpoint` がリクエストごとに `inspect.signature(func)` を再計算

- **ファイル**: [src/fast_domain/endpoints/list.py:91, 122](../../../src/fast_domain/endpoints/list.py#L91-L122)
- **概要**: `read_endpoint` / `create_endpoint` / `update_endpoint` / `delete_endpoint` はデコレータ適用時に `original_sig = inspect.signature(func)` を一度だけ取得しているが、`list_endpoint` は wrapper 内で毎回 `sig = inspect.signature(func)` を呼んでいる。
- **影響**: list 系 endpoint はダッシュボード等で高頻度に叩かれるため、毎リクエストの `inspect.signature` 呼び出しが累積する。
- **対応方針**: 他のデコレータと同じく `decorator(func)` の入口で `original_sig = inspect.signature(func)` を取得し、wrapper にクロージャで束ねる。

### PERF-2: `_apply_default_order_by_async` が無意味に async 化されている

- **ファイル**: [src/fast_domain/endpoints/list.py:38-53](../../../src/fast_domain/endpoints/list.py#L38-L53)
- **概要**: 関数本体に `await` が無いにも関わらず `async def` で宣言され、async wrapper 側から `await _apply_default_order_by_async(...)` で呼ばれている。中身は同名 sync 版と完全に同一。
- **影響**: 不要な coroutine フレーム生成と `await` のオーバーヘッド、可読性低下。
- **対応方針**: 関数を 1 本（`_apply_default_order_by`）に統合し、async/sync 双方の wrapper から直接呼ぶ。重複した branch ガード（`if default_order_by and not order_params.get("order_by"):`）も呼び出し側に統一。

### PERF-3: `delete_file` がエラー時に黙って False を返す

- **ファイル**: [src/fast_domain/files/service.py:169-175](../../../src/fast_domain/files/service.py#L169-L175)
- **概要**: `try/except Exception: return False` で全例外を握りつぶしている。
- **影響**: セキュリティ的にも運用的にも問題（後述 SEC-2 と関連）。例えば `resolve_storage_path` が `ValueError` を投げる正当なケース（不正パス）と「ファイルが既に消えている」ケースを区別できない。
- **対応方針**: 失敗理由を log に出すか、限定された例外（`FileNotFoundError`, `PermissionError` 等）のみ握り潰す。

---

## SEC: セキュリティ

### SEC-1: `FileConfig.resolve_storage_path` が絶対パス・パストラバーサルを許容

- **ファイル**: [src/fast_domain/files/config.py:116-124](../../../src/fast_domain/files/config.py#L116-L124)
- **概要**:
  ```python
  def resolve_storage_path(self, data_path, storage_path):
      path = Path(storage_path)
      if path.is_absolute():
          return path                     # 絶対パスはそのまま使う
      upload_root = self.resolve_upload_path(data_path)
      ...
      return Path(upload_root) / path     # 相対パスは join するだけ
  ```
  `path` が `..` を含んでいても `relative_to` 等のサニタイズが無く、`<upload_root>/../etc/passwd` のような結果が出ても通過する。さらに絶対パスは無条件で許可。
- **想定脅威**:
  - `delete_file()` の入口は内部呼び出しに限定されているが、引数源は DB の `storage_path` 列（[assets/api/routes.py:186, 234](../../../src/fast_domain/assets/api/routes.py#L186-L234)）や `file_upload_service.upload_file` の戻り値。DB が改ざんされた場合、`upload_root` の外側のファイルを `unlink` できる可能性がある。
  - 現状のテーブル設計では `storage_path` は string で制約が無く、admin が任意値を入れられる。
- **対応方針**:
  - `resolve_storage_path` に `Path.resolve(strict=False).relative_to(upload_root)` 相当のチェックを追加し、upload_root 配下に閉じない場合は `ValueError` を上げる。
  - 絶対パスを引数として渡す API 用途が無いことを確認したうえで、絶対パス分岐を削除する（必要なら whitelist 設定を導入）。

### SEC-2: `delete_file` の例外握り潰しが SEC-1 を覆い隠す

- **ファイル**: [src/fast_domain/files/service.py:169-175](../../../src/fast_domain/files/service.py#L169-L175)
- **概要**: PERF-3 と同源。`resolve_storage_path` が将来 `ValueError` で trav 検出を投げた場合に、`delete_file` が無言で False を返してしまうと検知できない。
- **対応方針**: SEC-1 と同 PR で、`ValueError`（不正パス）を捕捉せず log/raise する形に変える。

### SEC-3: bytes アップロード経路に `validate_file` が無く、拡張子・MIME チェックを呼び出し側任せにしている

- **ファイル**: [src/fast_domain/files/service.py:133-148](../../../src/fast_domain/files/service.py#L133-L148)
- **概要**: `upload_file(file: bytes, filename=..., ...)` の経路は size チェックのみで、`validate_file` 相当が走らない。`generate_safe_filename` は `Path(filename).suffix.lower()` を使うため、`.exe` 等のままディスクに書き込まれる。
- **影響**: 内部利用 (assets ingestion 等) が正しくバリデーション済み bytes を渡している前提に依存している。consumer project が bytes 経路を直接使うと拡張子検査がバイパスされる。
- **対応方針**:
  - bytes 経路でも `validate_extension(filename)` / `validate_mime_type(content_type)` の専用ヘルパを通す。
  - もしくは「bytes 経路は内部用で必ず caller 側で検証必須」を docstring と guide に明記する。

### SEC-4: MIME 推定が filename ベースで、コンテンツの magic-byte 検査を行っていない

- **ファイル**: [src/fast_domain/files/service.py:55, 93, 152](../../../src/fast_domain/files/service.py#L55-L152)
- **概要**: `mimetypes.guess_type(file.filename)` で MIME を推定している。拡張子と MIME の両方を whitelist で絞っているが、ファイル内容と拡張子の不一致は検知できない（例: `.png` の中身が PHP）。
- **影響**: 直接配信は assets media endpoint 経由でのみ行うため XSS 等の即時被害は限定的だが、`Content-Type` を見るクライアントが他の文脈でファイルを開いた際に問題になりうる。
- **対応方針**: `python-magic` 等の magic-byte 検査を導入するか、画像については Pillow の `verify()` ベースの検査（既に assets 側で一部実施）を generic file にも適用する。

---

## COMPAT: 後方互換のために残存している記述

### COMPAT-1: `FileConfig.upload_general_path` と `resolve_upload_general_path`

- **ファイル**: [src/fast_domain/files/config.py:14, 111-114](../../../src/fast_domain/files/config.py#L111-L114)
- **概要**: `upload_general_path` は legacy (kind 分離前) 互換のために残されているフィールド。issue #032 で kind 別 path に分離された後、`resolve_upload_general_path()` の呼び出し元は無く、`upload_general_path` を設定する箇所もない。
- **対応方針**:
  - `upload_general_path` フィールドと `resolve_upload_general_path()` を削除候補としてマーク。
  - guide / config_hook 例での参照が残っていないか確認したうえで段階削除。

### COMPAT-2: `FileConfig.get_category_dir`

- **ファイル**: [src/fast_domain/files/config.py:126-127](../../../src/fast_domain/files/config.py#L126-L127)
- **概要**: `get_upload_dir(..., upload_kind="file", group=category)` の thin wrapper。consumer project 互換のため残されている可能性が高いが、grep 限りでは production 側の参照は見つからなかった。
- **対応方針**: 参照を再確認のうえ、無ければ削除。残す場合は docstring に互換用と明記。

---

## COMMON: 共通化できるコード

### COMMON-1: 5 つのデコレータで sync/async wrapper の分岐パターンが完全重複

- **ファイル**:
  - [endpoints/read.py:24-66](../../../src/fast_domain/endpoints/read.py#L24-L66)
  - [endpoints/create.py:29-145](../../../src/fast_domain/endpoints/create.py#L29-L145)
  - [endpoints/update.py:33-166](../../../src/fast_domain/endpoints/update.py#L33-L166)
  - [endpoints/delete.py:26-107](../../../src/fast_domain/endpoints/delete.py#L26-L107)
  - [endpoints/list.py:64-127](../../../src/fast_domain/endpoints/list.py#L64-L127)
- **概要**: 各デコレータが下記パターンを重複して書いている:
  ```python
  if inspect.iscoroutinefunction(func):
      @wraps(func)
      async def async_wrapper(*args, **kwargs): ...
      _hide_parameter_from_signature(func, "_<type>_result", async_wrapper)
      return async_wrapper

  @wraps(func)
  def sync_wrapper(*args, **kwargs): ...
  _hide_parameter_from_signature(func, "_<type>_result", sync_wrapper)
  return sync_wrapper
  ```
- **対応方針**: `endpoints/base.py` に `make_endpoint_decorator(sync_impl, async_impl, *, result_param_name)` ファクトリを追加し、各デコレータは `_perform_create_sync` / `_perform_create_async` 等の本体実装のみを書く形に整理する。

### COMMON-2: 「外部セッション vs 内部 transaction」の if/else が create / update / delete で重複

- **ファイル**:
  - [endpoints/create.py:60-76, 118-134](../../../src/fast_domain/endpoints/create.py#L60-L134)
  - [endpoints/update.py:97-114, 145-162](../../../src/fast_domain/endpoints/update.py#L97-L162)
  - [endpoints/delete.py:51-64, 89-102](../../../src/fast_domain/endpoints/delete.py#L51-L102)
- **概要**: いずれも下記パターン:
  ```python
  if session is not None:
      result = _execute(session, ...)
      session.commit()
      session.refresh(result['_model'])
      result['item'] = result['_model'].to_dict()
      return result
  with get_reusable_sync_transaction() as session_ctx:
      return _execute(session_ctx, ...)
  ```
  3 デコレータ × sync/async = 6 箇所で同一形が繰り返されている。
- **対応方針**: `endpoints/base.py` に `run_in_session_context(session, executor)` 的な context manager を追加し、commit/refresh/to_dict の差し替えロジックを 1 箇所に寄せる。

### COMMON-3: `_call_with_optional_result` / `_fetch_model_by_lookup` の sync/async ペアが薄い差分で 2 重定義

- **ファイル**: [endpoints/base.py:42-145](../../../src/fast_domain/endpoints/base.py#L42-L145)
- **概要**: sync 版と async 版で `await` の有無以外は同一。
- **対応方針**:
  - 短期: 現状維持（重複は許容範囲）。
  - 長期: 「sync の logic を 1 本書いて async は wrapper で呼ぶ」スタイルに変えるか、`asyncwhatever` 系ヘルパの導入を検討する。本 issue では COMMON-1 / COMMON-2 のリファクタリングを終えてから判断する。

### COMMON-4: bytes アップロード経路と UploadFile 経路の戻り値構築が二重

- **ファイル**: [src/fast_domain/files/service.py:78-103, 133-162](../../../src/fast_domain/files/service.py#L78-L162)
- **概要**: 両経路とも下記の dict を構築している:
  ```python
  {"file_path": ..., "relative_path": ..., "original_filename": ..., "file_size": ..., "mime_type": ..., "file_extension": ...}
  ```
- **対応方針**: `_build_upload_metadata(file_path, original_filename, size, mime_type)` をプライベートヘルパに切り出して両経路から呼ぶ。

---

## DEAD: デッドコード / 宣言と挙動の不一致

### DEAD-1: `FileUploadService.get_resource_type_from_mime` は未使用

- **ファイル**: [src/fast_domain/files/service.py:177-187](../../../src/fast_domain/files/service.py#L177-L187)
- **検証**: `rg "get_resource_type_from_mime"` ではこの定義以外ヒットなし（テスト・production 共に呼び出し無し）。
- **対応方針**: 削除。assets 側で必要になる場合は assets 配下の utility として再定義する。

### DEAD-2: `list_endpoint` だけが `_hide_parameter_from_signature` を呼んでいない

- **ファイル**: [src/fast_domain/endpoints/list.py:64-127](../../../src/fast_domain/endpoints/list.py#L64-L127)
- **概要**: 他 4 デコレータは `_hide_parameter_from_signature(func, "_<type>_result", wrapper)` を呼ぶが、`list_endpoint` は呼ばない。`_list_result` パラメータを使う endpoint を書くと FastAPI のシグネチャ解析対象に残ってしまう（GET なので Body 解釈は走らないが、OpenAPI 上に Query として露出するリスクがある）。
- **対応方針**: 他デコレータと同じく `_hide_parameter_from_signature(func, "_list_result", async_wrapper/sync_wrapper)` を追加し、guide の Optional Result Pattern の挙動を一致させる。

### DEAD-3: `endpoints/__init__.py` がプライベート関数を再エクスポート

- **ファイル**: [src/fast_domain/endpoints/__init__.py:1-25](../../../src/fast_domain/endpoints/__init__.py#L1-L25)
- **概要**: `_call_with_optional_result`, `_fetch_model_by_lookup`, `_hide_parameter_from_signature` 等の `_` プレフィックスシンボルを `__all__` に並べて公開している。consumer project からの使用を意図したものか、内部の name leak か、意図が曖昧。
- **対応方針**:
  - 公開 API として残すなら `_` プレフィックスを外して rename する。
  - 内部用なら `__all__` から除外し、公開フラグを下げる。
  - 過去 issue（#067 `assets refactoring`）で類似の leak が整理された経緯があるため、合わせて整理する。

---

## 実装計画

着手は重要度順に下記 4 ステージに分ける。

1. **Stage A (SEC)** — SEC-1 / SEC-2 を 1 PR にまとめて対応。`resolve_storage_path` に upload_root の subpath チェックを追加し、`delete_file` の例外握り潰しを限定する。SEC-3 は bytes 経路に `validate_file` 相当を追加。SEC-4 は別 issue 化検討。
2. **Stage B (DEAD / PERF)** — DEAD-1（`get_resource_type_from_mime` 削除）、DEAD-2（`list_endpoint` の signature 隠蔽）、PERF-1（list_endpoint の signature キャッシュ）、PERF-2（`_apply_default_order_by_async` 統合）。低リスクで PR を細かく分割。
3. **Stage C (COMMON)** — COMMON-1 / COMMON-2 を base.py のヘルパ追加で吸収する大規模 PR。COMMON-3 は別途検討、COMMON-4 は file service 専用。
4. **Stage D (COMPAT)** — COMPAT-1 / COMPAT-2 / DEAD-3 を整理。consumer project 影響を確認のうえ削除/rename。

各ステージは完了時点で次のテストを通す:

```bash
poetry run pytest tests/unit_tests/test_file_upload_service.py tests/unit_tests/endpoints tests/integration_tests/test_file_upload_routes.py
```

assets 経由の振る舞い変化が出る可能性があるため、SEC-1 対応 PR では assets の integration / runtime E2E (`poetry run e2e all`) も確認する。

## 完了基準

- 上記 14 項目の各 finding について、対応・据え置き（理由つき）・別 issue 切り出しのいずれかを記載した完了メモを残す。
- Stage A / Stage B のテストがグリーン。
- `docs/guides/files/`、`docs/guides/decorators/` の記述と実装が整合。
- 必要であれば runtime E2E（`poetry run e2e all`）を実行し、結果を completed issue に追記。

## 関連ドキュメント

- [docs/guides/files/README.md](../../guides/files/README.md)
- [docs/guides/decorators/README.md](../../guides/decorators/README.md)
- [Issue #032: assets と通常ファイルアップロードの保存先分離とグループ指定対応](../completed/032_separate_asset_and_file_upload_locations.md)
- [Issue #056: assets の visibility 導入と asset-aware media 配信 endpoint 整備](../completed/056_asset_visibility_and_media_delivery.md)
- [Issue #067: assets 機能のリファクタリング — 後方互換残存・重複記述・パフォーマンス低下箇所](../completed/067_assets_refactoring_backward_compat_duplicate_performance.md)
- [Issue #088: external_url_fetch SSRF controls](../completed/088_external_url_fetch_ssrf_controls.md)
- [Issue #090: upload and image processing DoS limits](../completed/090_upload_and_image_processing_dos_limits.md)
- [Issue #102: assets 機能のリファクタリング — パフォーマンス・セキュリティ・構造化・テスト不足](../completed/102_assets_refactoring_perf_security_structure_tests.md)

---

## Progress 2026-05-10

Completed in this pass:

- SEC-1: `FileConfig.resolve_storage_path()` now resolves candidate paths
  against the configured upload root and rejects traversal / outside-root paths.
  Absolute paths remain usable only when they resolve inside the upload root.
- SEC-2 / PERF-3: `FileUploadService.delete_file()` no longer swallows invalid
  storage paths. It lets `ValueError` surface and only treats filesystem delete
  failures as a failed delete.
- SEC-3: bytes uploads now validate filename extension and MIME allowlists before
  writing.
- COMMON-4: upload metadata validation is shared through
  `validate_file_metadata(...)`; returned metadata shape is unchanged.
- DEAD-1: removed unused `get_resource_type_from_mime()`.
- DEAD-2 / PERF-1 / PERF-2: `list_endpoint` now captures the original signature
  at decoration time, hides `_list_result` from FastAPI inspection, and uses the
  sync default-order helper from both sync and async wrappers.

Verified:

```bash
poetry run pytest tests/unit_tests/test_file_upload_service.py tests/unit_tests/endpoints/test_endpoint_decorators.py tests/unit_tests/endpoints/test_decorators_async.py tests/integration_tests/test_file_upload_routes.py -q
poetry run pytest tests/unit_tests/assets/test_sync_asset_ingestion_service.py tests/integration_tests/assets/test_asset_crud_endpoints.py -q
```

Still open:

- SEC-4 magic-byte/content inspection remains a separate design decision.
- COMMON-1 / COMMON-2 / COMMON-3 remain open because they are broader decorator
  refactors and should be done with dedicated behavior-preserving tests.
- COMPAT-1 / COMPAT-2 / DEAD-3 remain open. Current repo references still use
  `upload_general_path` / `resolve_upload_general_path`, and package-level
  private endpoint exports need compatibility confirmation before removal.

---

## Progress 2026-05-10 follow-up

Completed in this pass:

- SEC-4: Added lightweight header sniffing for known binary upload formats
  (JPEG, PNG, GIF, WebP, MP4, MOV, WebM, AVI, MP3, WAV, Ogg, PDF). Uploads with
  allowed extensions/MIME types but mismatched content are rejected before
  storage. Text/Markdown uploads reject NUL bytes.
- COMMON-1: Added `_decorate_endpoint(...)` in `endpoints/base.py` and applied it
  to CRUD endpoint decorators so sync/async wrapper creation and injected result
  signature hiding are shared.
- COMMON-2: Added `_run_write_operation_sync(...)` and
  `_run_write_operation_async(...)` for the external-session vs internal
  transaction branch, and applied them to create/update/delete decorators.
- COMMON-3: Reduced sync/async duplication in optional-result handling and
  lookup fetch helpers through shared finalization, lookup-value, and 404 helper
  functions.
- COMPAT-1 / COMPAT-2: Kept `upload_general_path`,
  `resolve_upload_general_path(...)`, and `get_category_dir(...)` as
  compatibility APIs because repo tests/docs and likely downstream projects still
  reference them. Added comments/docstrings marking the preferred modern
  helpers.
- DEAD-3: Stopped exporting private endpoint helpers from
  `fast_domain.endpoints`; they remain importable from
  `fast_domain.endpoints.base` for internal tests and maintenance.

Verified so far:

```bash
poetry run pytest tests/unit_tests/test_file_upload_service.py tests/unit_tests/endpoints tests/integration_tests/test_file_upload_routes.py tests/integration_tests/test_repository_pattern_a.py tests/integration_tests/test_auth_decorator_crud_integration.py -q
poetry run pytest tests/unit_tests/assets/test_sync_asset_ingestion_service.py tests/integration_tests/assets/test_asset_crud_endpoints.py -q
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov -q
poetry run ruff check src/fast_domain/files/config.py src/fast_domain/files/service.py src/fast_domain/endpoints tests/unit_tests/test_file_upload_service.py tests/unit_tests/endpoints tests/integration_tests/test_file_upload_routes.py tests/integration_tests/assets/test_asset_crud_endpoints.py
PYTHONUTF8=1 PYTHONIOENCODING=utf-8 FAST_DOMAIN_SERVER_PORT=8114 poetry run e2e all
```

Note: On Windows, the first runtime E2E attempt without UTF-8 environment
variables failed during server startup because a PostgreSQL bootstrap log line
contained a Unicode check mark that CP932 could not encode. The UTF-8 rerun
passed. Port 8114 was used to avoid a stale listener detected on 8112.

---

## Completed 2026-05-11

All tracked findings in this issue are now handled:

- Stage A/B items were completed in the first pass.
- SEC-4, COMMON-1/2/3, COMPAT-1/2, and DEAD-3 were completed in the follow-up
  pass.
- Runtime E2E was rerun successfully with UTF-8 environment variables.
