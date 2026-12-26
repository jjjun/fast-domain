# Logging Guide for fast-domain

## 方針

fast-domain のロギングは `basekit.logging` を基盤にしています。
新しいコードでは `repom.logging.get_logger` や `fast_domain.logging` wrapper を使わず、
`fast_domain.get_fast_domain_logger(__name__)` を使ってください。
この関数が fast-domain 用の namespace と config 由来のログ設定
（`log_file_path` と `level=config.log_level`）を `basekit.logging.get_logger` に渡します。

```python
from fast_domain import get_fast_domain_logger

logger = get_fast_domain_logger(__name__)
```

`src/fast_domain/__init__.py` は module import 時の循環を避けるため、config を遅延 import する
`_get_config()` を経由して同じ helper を提供しています。

`logging.getLogger(__name__)` を使うモジュールもあります。その logger は `fast_domain` logger に
伝播するため、`get_fast_domain_logger` が最初に呼ばれた時点で構成された handler が使われます。

`basekit.logging.get_logger` を直接呼ぶと `level` の既定値は `DEBUG` です。
最初の logger 呼び出しでそれを使うと `LOG_LEVEL` が無視されるため、fast-domain 内部では
`basekit.logging.get_logger` を直接 import せず、上記の helper を使います。
この規則の対象は `get_logger` です。`basekit.logging` のほかのシンボルは、必要なモジュールで
import します（[使わない import](#使わない-import) を参照）。

## ログ名前空間

fast-domain 内部の logger namespace は `fast_domain` です。

例:

- `src/fast_domain/routes.py` -> `fast_domain.routes`
- `src/fast_domain/invoke/service.py` -> `fast_domain.invoke.service`

`basekit.logging.get_logger()` は `logger_name` と `name` を連結するため、
`__name__` をそのまま渡すと `fast_domain.fast_domain.routes` のように重複します。
`get_fast_domain_logger(__name__)` は内部で `fast_domain.` prefix を取り除いてから渡すため、
`__name__` をそのまま渡して構いません。

## ログファイル

`FastDomainConfig` は `basekit.config_hook.Config` を継承しているため、次の logging path を持ちます。

- `config.log_path`
- `config.log_file`
- `config.log_file_path`

デフォルトでは次の形式で日次ログファイルが作成されます。

```text
data/fast_domain/logs/
  main_2026-05-19.log
  test_2026-05-19.log
```

- ファイル形式: `<区分>_<YYYY-MM-DD>.log`
- 通常環境: `main_<YYYY-MM-DD>.log`
- `EXEC_ENV=test`: `test_<YYYY-MM-DD>.log`
- 保持期間: `basekit.logging` default の 30 日

## ログレベル

ログレベルは `config.log_level`（`basekit.config_hook.Config` 由来）で決まり、
`get_fast_domain_logger` が `level=config.log_level` として渡します。

- 環境変数 `LOG_LEVEL`（`DEBUG` / `INFO` / `WARNING` など）が設定されていればそれを使う。
  不正な値は `ValueError`
- 未設定の場合、正規化後の `exec_env` が `"prod"` なら `INFO`、それ以外は `DEBUG`。
- コードから `config.log_level` に値を設定した場合は、その値が優先される

ログレベルは `fast_domain` logger の handler を最初に構成するときに適用されます。

## アプリケーション側の logging 設定

親アプリケーションが `logging.basicConfig()` または `dictConfig()` を使って root logger を設定している場合、その設定が優先されます。
fast-domain 側で root logger の bootstrap helper は追加しません。ライブラリとして使われる場合は、親アプリケーションの logging 設定に従います。

## SQLAlchemy logging

`FastDomainConfig` にも `basekit.config_hook.Config` にも `enable_sqlalchemy_echo` /
`sqlalchemy_echo_level` はありません。`get_fast_domain_logger` は `getattr(config, ..., 既定値)` で
読むため、fast-domain config からは常に `False` / `"INFO"` になり、fast-domain 側の設定で
SQLAlchemy echo を切り替えることはできません。

SQLAlchemy の echo は repom の config が制御します。

- `repom.config.config.enable_sqlalchemy_echo` / `sqlalchemy_echo_level`
- 環境変数 `SQLALCHEMY_ECHO` / `SQLALCHEMY_ECHO_LEVEL`
  （fast-domain の config hook が repom の env override として適用する。
  詳細は [config_hook.md](./config_hook.md) の "repom runtime env overrides"）

SQLAlchemy query log の handler / bootstrap 挙動は `basekit.logging` を基準にします。
repom 側の guide は repom ORM integration を確認するときの補助資料です。

## 使わない import

fast-domain 内部では次の import を追加しないでください。

```python
from fast_domain.logging import get_logger
from repom.logging import get_logger
from basekit.logging import get_logger  # src/fast_domain/__init__.py 以外
```

`fast_domain.logging` wrapper は存在しません。`repom.logging` は repom 自身の互換 API として残りますが、fast-domain の logging は `fast_domain.get_fast_domain_logger` を経由して `basekit.logging` を利用します。

`basekit.logging` の `get_logger` を import するのは `src/fast_domain/__init__.py` だけです。
`tests/unit_tests/test_logging.py` は、それ以外のモジュールにある次の import を検出します。

- `from basekit.logging import get_logger`
- `from basekit.logging import *`
- `import basekit.logging` と `from basekit import logging`（モジュールそのものの import）

`get_logger` 以外のシンボルを `from basekit.logging import <名前>` の形で import することは、
この規則の対象外です。たとえば `src/fast_domain/arq/launcher.py` は、arq ワーカーの出力を日付別の
ログファイルに書くために `from basekit.logging import DateNamedDailyFileHandler` と書いています。

`repom.logging.get_logger` の import を検出するテストはありません。

## テストでの扱い

通常の feature test では logging handler の詳細や保持期間を fast-domain 側で再検証しません。
handler、日次ファイル、保持期間の挙動は `basekit` 側の logging tests を基準にします。

fast-domain 側では次を確認します。

- `fast_domain.logging` wrapper が存在しないこと
- `src/fast_domain/__init__.py` 以外に、`basekit.logging` の `get_logger` の import、
  `from basekit.logging import *`、モジュールそのものの import（`import basekit.logging`、
  `from basekit import logging`）がないこと
- `get_fast_domain_logger` が `config.log_level`（`LOG_LEVEL`）を logger に適用すること
- config hook standalone test が通ること

## 関連ファイル

- `src/fast_domain/config.py`
- `src/fast_domain/__init__.py`
- `basekit.logging`
