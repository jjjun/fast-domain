# Issue: fast-domain の後方互換残存とデッドコード整理 (mine-py 単独 consumer 前提)

## ステータス
- **作成日**: 2026-05-19
- **優先度**: 低
- **複雑度**: 中
- **前提**: fast-domain を利用する consumer project は現在 `mine-py` のみ。
  mine-py 側で対応すれば後方互換層を削除できる。

## 問題説明

`fast_domain.dependencies` / `fast_domain.schemas` 周辺のほか、issue #127 / #128 で
「downstream 互換のため残置」と判断された記述が複数残っている。
consumer が mine-py のみであることが確認できたので、mine-py 側の影響を確認しつつ
段階的に削除する。

mine-py に対する grep 結果 (`mine-py/src`, `mine-py/tests`, `mine-py/scripts`,
`mine-py/tasks.py` を対象、`submod/` 配下は除外):
- `upload_general_path` / `resolve_upload_general_path` / `get_category_dir` → 0 件
- `TaskLog.is_running` プロパティ / `TaskLogFilterParams.is_running` → 0 件
- `CachedTaskMetadata` エイリアス → 0 件
- `ListResponse` / `ItemResponse` / `CreateResponse` / `UpdateResponse` /
  `DeleteResponse` (非 generic) → 0 件
- `get_model_from_repository_class` → 0 件

つまり、以下はいずれも fast-domain 自身のテスト/guide だけを書き換えれば
削除できる。

---

### DEAD-1: `find_and_serialize()` の `is_async` パラメータが未使用

- **ファイル**: [src/fast_domain/dependencies.py:98-128](../../../src/fast_domain/dependencies.py#L98-L128)
- **概要**:
  - `find_and_serialize(...)` に `is_async: bool = False` 引数が宣言されているが、
    関数本体で参照されていない。
  - 非同期版は別関数 `async_find_and_serialize(...)` として既に分離されており、
    `is_async` を見るコードパスは存在しない。
  - 呼び出し側 (`endpoints/list.py`, tests, guide のサンプル) も誰も
    `is_async=...` を渡していない。mine-py も未使用。
- **対応方針**: `is_async` 引数を削除する。

---

### COMPAT-1: 非ジェネリック版の Response モデル群

- **ファイル**: [src/fast_domain/schemas.py:16-59, 171-190](../../../src/fast_domain/schemas.py#L16-L59),
  [src/fast_domain/dependencies.py:16-22, 161-166](../../../src/fast_domain/dependencies.py#L161-L166)
- **概要**:
  - `ListResponse` / `ItemResponse` / `CreateResponse` / `UpdateResponse` /
    `DeleteResponse` (非 generic) は docstring に
    "non-generic version for backward compatibility" と明記されている。
  - fast-domain `src/` の `response_model=` は `Generic*Response` 系のみを使用。
  - mine-py `src/` / `tests/` でも非 generic 版の利用は 0 件。
- **対応方針**:
  - guide サンプル (`docs/guides/decorators/*.md`,
    `docs/guides/async_support_guide.md`) を `Generic*Response[...]` ベースへ
    更新。
  - `schemas.py` から非 generic 版および `dependencies.py` の re-export を削除。
  - `Generic*` プレフィックスを外して `ListResponse` 等を generic 版にリネーム
    する案も検討（命名が短くなる）。

---

### COMPAT-2: `dependencies.py` の repom 互換 re-export

- **ファイル**: [src/fast_domain/dependencies.py:9-22, 161-177](../../../src/fast_domain/dependencies.py#L161-L177)
- **概要**:
  - `create_repository_instance` / `get_model_from_repository_class` は issue #135 で
    repom 側に公開された後の再 export。
  - `create_repository_instance` は fast-domain 内部 (endpoints/create.py,
    endpoints/base.py, dependencies.py) で利用されているため、本体実装は
    `repom.repositories` から import するように直し、`fast_domain.dependencies`
    の `__all__` からは外す。
  - `get_model_from_repository_class` は fast-domain 内で未使用、mine-py でも
    未使用。
- **対応方針**:
  - fast-domain の内部利用箇所を `from repom.repositories import
    create_repository_instance` 直 import に書き換え、`dependencies.py` の
    re-export を撤去。
  - guide (`docs/guides/repository_pattern_guide.md`) も repom 直接 import に
    書き換える。

---

### COMPAT-3: `FileConfig` の legacy upload-path API (#128 で残置と判断したもの)

- **ファイル**:
  - [src/fast_domain/files/config.py:14-16](../../../src/fast_domain/files/config.py#L14)
    (`upload_general_path` フィールド)
  - [src/fast_domain/files/config.py:113-121](../../../src/fast_domain/files/config.py#L113)
    (`resolve_upload_general_path`)
  - [src/fast_domain/files/config.py:140-142](../../../src/fast_domain/files/config.py#L140)
    (`get_category_dir`)
- **概要**: issue #128 では「downstream 互換のため残置」と判断したが、唯一の
  consumer である mine-py は一切利用していない。
- **mine-py 側の必要対応**: なし。
- **fast-domain 側の必要対応**:
  - 上記 3 つを削除。
  - 以下のテストを `upload_file_path` / `resolve_upload_group_path(...)` /
    `get_upload_dir(...)` ベースに書き換え:
    - [tests/unit_tests/test_config.py:128-142](../../../tests/unit_tests/test_config.py#L128-L142)
    - [tests/integration_tests/test_info_routes.py:83-162](../../../tests/integration_tests/test_info_routes.py#L83-L162)
    - [tests/integration_tests/test_file_upload_routes.py:21](../../../tests/integration_tests/test_file_upload_routes.py#L21)
    - [tests/integration_tests/assets/conftest.py:85](../../../tests/integration_tests/assets/conftest.py#L85)
  - guide ([docs/guides/config_hook.md:38, 55](../../guides/config_hook.md)) の
    legacy 記述を削除。

---

### COMPAT-4: `TaskLog.is_running` プロパティと `TaskLogFilterParams.is_running` フィルタ (#127 で残置と判断したもの)

- **ファイル**:
  - [src/fast_domain/invoke/models.py:78-93](../../../src/fast_domain/invoke/models.py#L78)
    (`is_running` プロパティ・`to_dict()` への合成)
  - [src/fast_domain/invoke/repository.py:130-143](../../../src/fast_domain/invoke/repository.py#L130)
    (`TaskLogFilterParams.is_running` 用のフィルタ条件)
- **概要**: DB カラム `is_running` は alembic で drop 済 (mine-py の
  `alembic/versions/b7c8d9e0f1a2_*.py` 参照)。プロパティ / クエリパラメータは
  `status` ベースの API 表層互換のみで存在している。mine-py の Python コードは
  これらを参照していない。
- **影響範囲**: fast-domain の API 仕様 (`/tasks/logs?is_running=true`,
  TaskLogResponse の `is_running` フィールド) が breaking change になる。
- **mine-py 側の必要対応**:
  - mine-py 自身の Python コードは未使用なのでコード変更は不要。
  - mine-py 配下に fast-domain の `/tasks/logs` を叩く外部クライアント (Web UI,
    管理コンソール等) があれば、`?status=running` (queued を含めるなら
    `?status=queued&status=running`) に置き換える。本リポジトリ調査では
    Python 側で見つからなかったため、フロント / ops ツール側の確認が要。
- **fast-domain 側の必要対応**:
  - `TaskLog.is_running` プロパティと `to_dict()` への合成を削除。
  - `TaskLogFilterParams.is_running` フィールドと `_build_filters` の分岐を削除。
  - 関連 unit / integration test
    (`tests/unit_tests/invoke/test_tasklog_manager.py`,
    `tests/unit_tests/invoke/test_invoke_repository.py`,
    `tests/integration_tests/invoke/test_arq_cron_bridge.py`,
    `tests/integration_tests/invoke/test_invoke_routes.py`,
    `tests/integration_tests/invoke/test_task_log_retention_cron.py`,
    `tests/unit_tests/tasks/test_task_log_retention.py`,
    `tests/unit_tests/invoke/test_invoke_executor.py`)
    を `status` ベースに書き換え。
  - guide ([docs/guides/invoke/api.md:175](../../guides/invoke/api.md),
    [docs/guides/invoke/configuration.md:185](../../guides/invoke/configuration.md))
    を `?status=...` 表記に更新。

---

### COMPAT-5: `CachedTaskMetadata` エイリアス

- **ファイル**: [src/fast_domain/invoke/registry.py:45-46](../../../src/fast_domain/invoke/registry.py#L45)
- **概要**: `CachedTaskMetadata = TaskMetadata` の Backward compatibility alias。
  fast-domain `src/` で利用しているのはテストのみ
  (`tests/unit_tests/invoke/test_registry.py`,
  `tests/unit_tests/invoke/test_invoke_service.py`)。mine-py 未使用。
- **対応方針**:
  - エイリアスを削除し、上記 2 テストの import を `TaskMetadata` に書き換え。

---

### 非対象: `config_hooks/model.py` の auth/invoke/assets 列挙 (誤分類だったもの)

[src/fast_domain/config_hooks/model.py:14-22](../../../src/fast_domain/config_hooks/model.py#L14-L22)
の `else` 分岐は当初「後方互換」とコメントされているが、再調査の結果これは
fast-domain standalone 実行時に **`RepomConfig` (`get_model_locations` を持たない)
に対して fast-domain のモデル探索パスを伝える現役のグルーコード**である。

- mine-py は `mine_py.config_hooks.model.apply_model_settings` (自前実装) を使い、
  fast-domain 側の `apply_model_settings` は通らない。
- `FastDomainConfig` は `get_model_locations()` を持つので `if` 分岐を通り、
  この `else` には入らない。
- `RepomConfig` には `get_model_locations()` が無いため、`else` 分岐が
  fast-domain standalone (例: SQLite runtime check) で唯一の供給源になる。

したがって mine-py 対応とは関係なく**残置が正しい**。

ただしコメントを「standalone 実行時に RepomConfig へ fast-domain モデルを伝える
グルー」と書き直して誤解を防ぐ（任意）。

---

## 期待される動作

- `find_and_serialize` の signature から `is_async` が消えている。
- 非 generic Response モデル群、`FileConfig` legacy API、`TaskLog.is_running`
  関連プロパティ / フィルタ、`CachedTaskMetadata` エイリアスが削除されている。
- `get_model_from_repository_class` re-export が `fast_domain.dependencies` から
  消えている。`create_repository_instance` は内部呼び出しも repom 直 import に
  揃っている。
- 関連 guide / tests が新 API ベースに更新されている。

## 実装計画

mine-py 側の事前準備:
- mine-py 配下に fast-domain `/tasks/logs?is_running=...` を叩く外部クライアントが
  無いことを確認する。あれば `?status=...` ベースに移行する。

fast-domain 側 (順序自由):
1. **DEAD-1**: `find_and_serialize()` の `is_async` 引数を削除。
2. **COMPAT-5**: `CachedTaskMetadata` エイリアスを削除し、テスト 2 ファイルを
   `TaskMetadata` に書き換え。
3. **COMPAT-3**: `FileConfig.upload_general_path` /
   `resolve_upload_general_path()` / `get_category_dir()` を削除し、依存
   テスト 4 ファイルと guide を更新。
4. **COMPAT-2**: `create_repository_instance` の内部利用を repom 直 import に
   書き換え、`dependencies.py` の `__all__` / 再 export から
   `create_repository_instance` / `get_model_from_repository_class` を撤去。
   guide を更新。
5. **COMPAT-1**: 非 generic Response モデルを削除。guide サンプルを
   `Generic*Response[...]` ベースに更新。`Generic` プレフィックスを外す
   リネームは別 commit。
6. **COMPAT-4** (breaking change): mine-py 外部クライアント側の対応が完了した
   ことを確認したうえで、`TaskLog.is_running` プロパティ /
   `TaskLogFilterParams.is_running` を削除。テスト 7 ファイルと guide 2 ファイルを
   更新。CHANGELOG / リリースノートに breaking change を明記。

## 完了基準

- DEAD-1 / COMPAT-1〜5 のいずれも削除と参照書き換えが終わり、
  `tests/unit_tests` / `tests/integration_tests` および関連 runtime E2E が通る。
- mine-py 側で fast-domain submodule を更新後、mine-py のテストが通る。

## 関連ドキュメント

- [issue #127: arq / invoke リファクタリング (互換棚卸し)](../completed/127_arq_invoke_refactoring_perf_security_compat.md)
- [issue #128: files / endpoints リファクタリング (互換棚卸し)](../completed/128_files_endpoints_refactoring_perf_security_compat.md)
- [issue #135: BaseRepository introspection を repom 側に公開](../completed/135_expose_repository_introspection_helpers_in_repom.md)
- [docs/guides/async_support_guide.md](../../guides/async_support_guide.md)
- [docs/guides/repository_pattern_guide.md](../../guides/repository_pattern_guide.md)
- [docs/guides/invoke/api.md](../../guides/invoke/api.md)
- [docs/guides/invoke/configuration.md](../../guides/invoke/configuration.md)
- [docs/guides/config_hook.md](../../guides/config_hook.md)
