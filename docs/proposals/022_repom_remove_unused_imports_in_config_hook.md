# Proposal #022: repom — config_hook.py の不要 import 除去

## Metadata

| Item | Value |
|------|---|
| ID | 022 |
| Target package | `repom` |
| Type | `bugfix` |
| Status | `draft` |
| Created | 2026-05-10 |
| Updated | 2026-05-10 |

---

## Summary

`repom/config_hook.py` の 2 行目に `from logging import config` という不要な import がある。
`config` という名前は同ファイルの `hook_config(config: dataclass)` の引数名と衝突しており、
import した `config` は実際には使われていない。
動作に影響はないが、誤解を招くため除去する。

---

## Background

fast-domain 側で `config_hook.py` の整理を行った際（2026-05-10）に、
`submod/repom/repom/config_hook.py` を参照したところ発見した。

---

## Current state and problem

### Current state

```python
# repom/config_hook.py（現状）
from dataclasses import dataclass
from logging import config   # ← 不要
from pathlib import Path
import os                    # ← os も未使用

def hook_config(config: dataclass) -> dataclass:
    ...
```

### Problem

- `from logging import config` は使われていない
- `config` という名前が引数 `config: dataclass` と同名のため、import が引数に隠蔽される
- `import os` も `hook_config()` 内で使われていない
- linter（flake8 / ruff）では F401 として検出される

---

## Proposed change

### Proposal

不要な import を 2 件除去する。

```python
# repom/config_hook.py（修正後）
from dataclasses import dataclass
from pathlib import Path


def hook_config(config: dataclass) -> dataclass:
    ...
```

### Non-goals

- `hook_config()` の中身は変更しない
- repom 側の設定値の見直しは行わない

---

## Impact

### Impact on repom

- `repom/config_hook.py` の先頭 2 行を削除するだけ
- 動作への影響なし

### Impact on fast-domain

なし

---

## Migration or rollout notes

- 変更後: `poetry run python -m py_compile repom/config_hook.py` で構文確認
- 変更後: `poetry run pytest` で既存テストが通ることを確認

---

## 関連ファイル

- `repom/config_hook.py`
