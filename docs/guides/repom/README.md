# fast_domain.repom (repom bridge layer)

`fast_domain.repom` は、repom から移管された FastAPI 向けの薄いブリッジパッケージです。
`fast_domain/db/` や `fast_domain/endpoints/` と同様のインフラ層で、feature ではありません
（FeatureDeclaration エントリや config トグルはありません）。

## 背景

repom はもともと汎用の SQLAlchemy 永続化パッケージですが、Web 層（FastAPI）の責務を
3 箇所抱えていました:

- `BaseModelAuto`: `mapped_column` の `info` メタデータから FastAPI/Pydantic の
  Create/Update/Response スキーマを自動生成する
- `build_order_by_query_depends()`: Repository 定義から OpenAPI の order_by enum を
  生成する FastAPI dependency
- `FilterParams.as_query_depends()`: `FilterParams` を FastAPI の Query パラメータへ
  変換する

repom commit 911f155（"feat!: move FastAPI-facing helpers out of repom"）でこれらは
repom から削除され、fast-domain がここに移管して引き継いでいます。repom は SQLAlchemy /
alembic / pydantic には依存しますが fastapi には依存しません。repom 側は AST ガード
テスト（`submod/repom/tests/unit_tests/test_no_fastapi_imports.py`）で fastapi の
import が repom に戻らないことを機械的に強制しています。

設計方針:

- **プラグイン/レジストリなし**: 素朴なサブクラス化と直接 import のみ。ランタイムの
  間接参照は追加しない（`WeakKeyDictionary` のスキーマキャッシュはそのまま移設）。
- **repom 側は変更しない**: `fast_domain.repom` は `submod/repom` に pin された
  revision を利用し、`submod/repom` を直接編集することはない。

## 何がここにあり、何が repom に残るか

| ここ (`fast_domain.repom`) から import | repom から import (変更なし) |
|---|---|
| `BaseModelAuto`, `SchemaGenerationError` | `BaseModel` |
| `FilterParams`（`as_query_depends()` 付き） | `database`, `custom_types`, `utility`, `mixins`, `scripts`, `config_hooks` |
| `build_order_by_query_depends()` | `BaseRepository`, `AsyncBaseRepository` |
| | `get_order_by_columns`, `get_order_by_values`, `get_order_by_default_value`, `VirtualColumnError` |
| | `MatchMode`, `MatchColumn`, `contains_column`, `prefix_column`, `gte_column`, `gt_column`, `lte_column`, `lt_column`（`FilterParams` の `field_to_column` 用） |
| | `create_repository_instance`, `get_model_from_repository_class`（この 2 つは `repom.repositories` から import する。`repom` のトップレベルからは import できない） |

`BaseRepository` / `AsyncBaseRepository` のサブクラス向けに、次の保護 API は
安定した拡張ポイントです: `_session_scope`, `_commit_or_flush`,
`_uses_internal_session`, `_has_soft_delete`, `_append_soft_delete_filter`,
`_base_select`, `set_find_option`。
アプリケーションコードから `repom.repositories._core` / `_order_by` を直接 import しないでください。

インポートルール:

```python
# Web 層のヘルパーは fast_domain.repom から
from fast_domain.repom import BaseModelAuto, FilterParams, build_order_by_query_depends

# 汎用 repom API は repom から（変更なし）
from repom import BaseRepository, AsyncBaseRepository
from repom.database import get_async_db_session
```

`AssetItemFilterParams(FilterParams)` のようなサブクラスの `as_query_depends()` 呼び出し
規約はそのまま変わりません — 継承元が `repom.FilterParams` から
`fast_domain.repom.FilterParams` に変わるだけです。

## モジュール構成

```
src/fast_domain/repom/
├── __init__.py          # BaseModelAuto, SchemaGenerationError, FilterParams,
│                         # build_order_by_query_depends を re-export
├── base_model_auto.py   # BaseModelAuto（repom.models.base_model.BaseModel を継承）
├── filter_params.py     # FilterParams(repom.FilterParams) + as_query_depends()
└── order_by.py          # build_order_by_query_depends()
                          # （repom.repositories.get_order_by_values /
                          #   get_order_by_default_value を呼び出す）
```

## 詳しいガイド

- [BaseModelAuto 完全ガイド](base_model_auto_guide.md) — スキーマ自動生成、
  `@response_field`、前方参照解決、複合主キー対応など
- [order_by / FilterParams の FastAPI 統合ガイド](order_by_and_filter_params_guide.md) —
  `build_order_by_query_depends()` と `FilterParams.as_query_depends()` の使い方

repom 側に残る repository / ORM の一次資料は引き続き `submod/repom/docs/guides/` を
参照してください（`submod/repom` が展開されている環境のみ）。
