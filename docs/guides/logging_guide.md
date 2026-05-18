# Logging Guide for fast-domain

**最終更新:** 2026-05-18

## 方針

fast-domain のロギングは `basekit.logging` を直接利用します。

新しいコードでは `repom.logging.get_logger` や `fast_domain.logging` wrapper を使わず、`basekit.logging.get_logger` に fast-domain 用の namespace と config 由来のログ設定を渡してください。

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

`src/fast_domain/__init__.py` のように module import 時の循環を避けたい場所では、config を遅延 import する helper 内で同じ引数を渡します。

## ログ名前空間

fast-domain 内部の logger namespace は `fast_domain` です。

例:

- `src/fast_domain/routes.py` -> `fast_domain.routes`
- `src/fast_domain/invoke/service.py` -> `fast_domain.invoke.service`

`basekit.logging.get_logger()` は `logger_name` と `name` を連結するため、`__name__` をそのまま渡すと `fast_domain.fast_domain.routes` のように重複します。fast-domain 内部では `__name__.removeprefix("fast_domain.")` を渡してください。

## ログファイル

`FastDomainConfig` は `basekit.config_hook.Config` を継承しているため、次の logging path を持ちます。

- `config.log_path`
- `config.log_file`
- `config.log_file_path`

デフォルトでは次の形式で日次ログファイルが作成されます。

```text
data/fast_domain/logs/
  main_2026-05-18.log
  test_2026-05-18.log
```

- ファイル形式: `<区分>_<YYYY-MM-DD>.log`
- 通常環境: `main_<YYYY-MM-DD>.log`
- `EXEC_ENV=test`: `test_<YYYY-MM-DD>.log`
- 保持期間: `basekit.logging` default の 30 日

## アプリケーション側の logging 設定

親アプリケーションが `logging.basicConfig()` または `dictConfig()` を使って root logger を設定している場合、その設定が優先されます。

fast-domain 側で root logger の bootstrap helper は追加しません。ライブラリとして使われる場合は、親アプリケーションの logging 設定に従います。

## SQLAlchemy logging

`basekit.logging.get_logger()` には、fast-domain config の SQLAlchemy echo 設定を渡します。

```python
logger = get_logger(
    "routes",
    logger_name="fast_domain",
    log_file_path=config.log_file_path,
    sqlalchemy_echo=getattr(config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(config, "sqlalchemy_echo_level", "INFO"),
)
```

SQLAlchemy query log の詳細な挙動は repom の guide を参照してください。

- `submod/repom/docs/guides/features/logging_guide.md`

## 使わない import

fast-domain 内部では次の import を追加しないでください。

```python
from fast_domain.logging import get_logger
from repom.logging import get_logger
```

`fast_domain.logging` wrapper は存在しません。`repom.logging` は repom 自身の互換 API として残りますが、fast-domain の logging は `basekit.logging` を直接利用します。

## テストでの扱い

通常の機能テストでは logging handler の詳細を fast-domain 側で再検証しません。日次 handler や保持期間の挙動は `basekit` / `repom` 側の logging tests を基準にします。

fast-domain 側では次を確認します。

- `fast_domain.logging` wrapper が存在しないこと
- fast-domain 内部で `repom.logging.get_logger` を import しないこと
- config hook standalone test が通ること

## 関連ファイル

- `src/fast_domain/config.py`
- `src/fast_domain/__init__.py`
- `submod/repom/docs/guides/features/logging_guide.md`
- `docs/issues/completed/114_repom_logging_migration.md`
- `docs/issues/completed/115_remove_fast_domain_logging_wrapper.md`
