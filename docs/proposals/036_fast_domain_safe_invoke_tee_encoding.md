# Proposal #036: fast-domain invoke tee output should be encoding-safe

## Metadata

| Item | Value |
|------|---|
| ID | 036 |
| Target package | `fast-domain` |
| Type | `bugfix` |
| Status | `implemented` |
| Created | 2026-05-22 |
| Updated | 2026-05-22 |

---

## Summary

Windows console の既定 encoding が `cp932` の環境で、`fast_domain.invoke`
の tracked CLI task が Unicode を含む stdout/stderr を tee output すると、
console 側の書き込みで `UnicodeEncodeError` が発生し、task 全体が失敗する。

TaskLog / API 側の capture buffer には元の Unicode を保持しつつ、console tee
側だけを encoding-safe な escape 表現に fallback する。

---

## Background

mine-py の production dry-run で、tracked invoke task の detail output に
`cp932` で表現できない文字が含まれ、`fast_domain.invoke.io_capture._Tee.write()`
内の `original.write(data)` が `UnicodeEncodeError` を送出した。

`PYTHONIOENCODING=utf-8` を明示すれば回避できるが、利用側 package の各 task が
出力を個別 sanitize する運用では再発しやすい。tee capture は fast-domain の共通
CLI tracking 基盤なので、fast-domain 側で扱う。

---

## Current state and problem

### Current state

`_Tee.write()` は original stream と capture buffer に同じ文字列を書き込む。

```python
def write(self, data):
    self.original.write(data)
    self.buffer.write(data)
```

CLI tracking では `config.tasks.enable_message_logging=True` の場合に
`capture_io(tee=True)` が使われる。API / arq worker 経由では `tee=False` のため、
この問題は主に CLI console output で発生する。

### Problem

- console 表示の encoding 都合で task の業務処理が失敗する。
- `original.write(data)` が先に失敗すると、capture buffer にも message が残らない。
- 利用側 package で ASCII sanitize しても、他 task の Unicode output で同じ問題が再発する。

---

## Proposed change

### Proposal

`fast_domain.invoke.io_capture._Tee.write()` を次の方針で修正する。

- capture buffer には元の `data` を先に書き込む。
- original stream への書き込みで `UnicodeEncodeError` が起きた場合だけ fallback する。
- fallback では stream encoding、例外の encoding、`ascii` の順に encoding を決める。
- console 側には `backslashreplace` で escape した文字列を書き込む。
- file-like object として `len(data)` を返す。

### Non-goals

- TaskLog に保存する文字列を ASCII sanitize しない。
- task 個別の output format は変更しない。
- `PYTHONIOENCODING` の運用指定を必須化しない。

---

## Impact

### Impact on fast-domain

- tracked CLI task の tee output が Windows `cp932` console でも失敗しにくくなる。
- TaskLog / API 側の captured message は元の Unicode を保持する。
- `_Tee.write()` の戻り値が `len(data)` になる。

### Impact on downstream packages

- mine-py など fast-domain 利用側 package で、Unicode output のためだけに
  task ごとの ASCII sanitize を入れる必要が下がる。
- console 表示では表現できない文字が `\uXXXX` のような escape 表現になる場合がある。

---

## Migration or rollout notes

利用側 package の設定変更は不要。既に `PYTHONIOENCODING=utf-8` を指定している環境でも
動作は変わらない。

---

## Related files

- `src/fast_domain/invoke/io_capture.py`
- `tests/unit_tests/invoke/test_io_capture.py`
- `docs/guides/invoke/README.md`
- `docs/guides/testing/README.md`
- `mine-py/docs/proposals/056_fast_domain_safe_invoke_tee_encoding.md`

---

## Verification

```bash
uv run pytest tests/unit_tests/invoke/test_io_capture.py -v
uv run ruff check src/fast_domain/invoke/io_capture.py tests/unit_tests/invoke/test_io_capture.py
```

---

## Discussion log

### 2026-05-22

- mine-py の production dry-run で `UnicodeEncodeError` が確認された。
- fast-domain 側の `_Tee.write()` が original stream を先に書くため、capture buffer
  にも message が残らないことを確認した。
- fast-domain 側で encoding-safe fallback を実装する方針とした。

---

## Decision

- Decision: Implemented
- Date: 2026-05-22
