# Logging Guide for fast-domain

**最終更新:** 2026-05-05

## 方針

fast-domain のロギングは repom の logging 機能を標準として使います。

fast-domain 側には独自の logging wrapper を置きません。新しいコードでは必ず
`repom.logging.get_logger` を直接 import してください。

```python
from repom.logging import get_logger

logger = get_logger(__name__)
```

`fast_domain.logging` は存在しません。互換 import を追加しないでください。

## 参照元

実装仕様、命名規則、config hook でのカスタマイズ、SQLAlchemy query log は repom の guide を基準にします。

- `submod/repom/docs/guides/features/logging_guide.md`

この guide は fast-domain 側での使い方と注意点だけを補足します。

## ログファイル

アプリケーション側が logging を設定していない場合、repom の default logging が使われます。

```text
data/repom/logs/
  main_2026-05-05.log
  test_2026-05-05.log
```

- ファイル形式: `<区分>_<YYYY-MM-DD>.log`
- 通常環境: `main_<YYYY-MM-DD>.log`
- `EXEC_ENV=test`: `test_<YYYY-MM-DD>.log`
- 保持期間: repom default の 30 日

`FastDomainConfig` は repom の `Config` 基底を継承するため、
`config.log_path` / `config.log_file` / `config.log_file_path` を持ちます。
ログ出力先や区分名を変える場合は repom の config hook と同じ setter を使います。

## アプリケーション側の logging 設定

親アプリケーションが `logging.basicConfig()` または `dictConfig()` を使って
root logger を設定している場合、その設定が優先されます。

```python
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("logs/app.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
```

この場合、fast-domain から出るログもアプリケーション側の handler に流れます。

## fast-domain 内部での使い方

```python
from repom.logging import get_logger

logger = get_logger(__name__)

def discover_routers(config):
    logger.info("Discovering routers")
```

注意点:

- module level で `logger = get_logger(__name__)` を一度だけ定義する。
- `from fast_domain.logging import get_logger` は使わない。
- `logging.getLogger(__name__)` を直接使わない。repom の default logging 初期化が走らないため。
- `setup_logging()` のような fast-domain 側 bootstrap を追加しない。

`repom.logging.get_logger(__name__)` は repom の logger namespace 配下に logger を作ります。
たとえば fast-domain の `fast_domain.routes` から呼ぶと、logger 名は
`repom.fast_domain.routes` になります。

## config hook でのカスタマイズ

ログ区分名や出力先を変える場合は、repom 側の config に対して設定します。
詳細は repom の logging guide と config hook guide を参照してください。

例:

```python
def hook_config(config):
    if config.package_name == "repom":
        config.log_file = "main"
    return config
```

fast-domain の `FastDomainConfig` は repom と同じ logging path 設定を持ちます。

## テストでの扱い

ログ出力を検証する場合は repom の logging test を基準にしてください。

- `submod/repom/tests/unit_tests/test_logging.py`

fast-domain 側では、通常の機能テストで logging handler の詳細を再検証しません。
ログそのものを assertion したい場合は pytest の `caplog` を使います。

## 関連ファイル

- `submod/repom/repom/logging.py`
- `submod/repom/docs/guides/features/logging_guide.md`
- `submod/repom/repom/_/config_hook.py`
- `docs/issues/completed/114_repom_logging_migration.md`
- `docs/issues/completed/115_remove_fast_domain_logging_wrapper.md`
