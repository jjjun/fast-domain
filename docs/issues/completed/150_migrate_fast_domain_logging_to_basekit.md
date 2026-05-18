# Issue: fast-domain logging import を basekit 前提で整理する

## ステータス

- **作成日**: 2026-05-18
- **更新日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中
- **状態**: 完了

## 問題

`basekit` を導入し、`FastDomainConfig` は `basekit.config_hook.Config` を直接継承するようになった。一方で、fast-domain 内の logging はまだ `repom.logging.get_logger` を利用していた。

`repom.logging` は互換 wrapper として残すが、fast-domain の repository / ORM 以外の共通基盤目的で `repom` に依存し続けると、`basekit` 切り出しの責務分離が中途半端になる。

## 方針

fast-domain 内部の logging は `basekit.logging.get_logger` を直接利用する。

```python
from basekit.logging import get_logger

from fast_domain.config import config

logger = get_logger(
    __name__.removeprefix("fast_domain."),
    logger_name="fast_domain",
    log_file_path=config.log_file_path,
    sqlalchemy_echo=getattr(config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(config, "sqlalchemy_echo_level", "INFO"),
)
```

`fast_domain.logging` wrapper は再導入しない。循環 import を避ける必要がある `src/fast_domain/__init__.py` では、既存の `_get_config()` / `_get_logger()` による遅延解決を維持する。

## 実装計画

- [x] `docs/guides/logging_guide.md` と `submod/repom/docs/guides/features/logging_guide.md` を確認する
- [x] fast-domain 内の `from repom.logging import get_logger` 利用箇所を一覧化する
- [x] 方針を `basekit.logging` 直接利用に決める
- [x] import / logger 初期化を `basekit.logging.get_logger` に置き換える
- [x] 文字化けしていた logging guide を UTF-8 日本語で再作成する
- [x] 関連 unit test を実行する
- [x] import 検索で `repom.logging` 利用が残っていないことを確認する
- [x] #149 の残作業チェックを更新する

## 実装済み

- `src/fast_domain/__init__.py`
- `src/fast_domain/routes.py`
- `src/fast_domain/invoke/api/routes.py`
- `src/fast_domain/invoke/registry.py`
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/info/service.py`

上記の `from repom.logging import get_logger` を `from basekit.logging import get_logger` に変更した。

`basekit.logging.get_logger()` には `logger_name="fast_domain"`、`config.log_file_path`、存在する場合のみ SQLAlchemy echo 設定を渡す。`FastDomainConfig` には repom 固有の SQLAlchemy echo 属性がないため、`getattr(..., default)` で default に倒す。

## 検証

```bash
uv run pytest tests/unit_tests/test_config_hook_standalone.py tests/unit_tests/test_routes.py
uv run ruff check src/fast_domain/__init__.py src/fast_domain/routes.py src/fast_domain/invoke/api/routes.py src/fast_domain/invoke/registry.py src/fast_domain/invoke/service.py src/fast_domain/info/service.py tests/unit_tests/test_config_hook_standalone.py
rg -n "from repom\.logging import get_logger|import repom\.logging|repom\.logging\.get_logger" src tests
```

## 完了条件

- fast-domain 内部コードが `repom.logging.get_logger` を直接使っていない
- fast-domain の logger namespace が `fast_domain.*` になる
- `fast_domain.logging` wrapper は存在しないまま
- logging guide に `basekit.logging` 直接利用方針が記載されている
- 関連 unit test が通る

## 関連ドキュメント

- [Issue #149](../active/149_extract_shared_infra_to_standalone_package.md)
- [Logging Guide](../../guides/logging_guide.md)
- [Proposal #027](../../proposals/027_repom_adopt_basekit_shared_infra.md)
- [Proposal #028](../../proposals/028_mine_py_migrate_shared_infra_to_basekit.md)
