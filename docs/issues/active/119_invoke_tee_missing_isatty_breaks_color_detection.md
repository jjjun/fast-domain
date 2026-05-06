# Issue: invoke の `_Tee` ラッパが `isatty()` を持たず、TTY 配下でも色が無効化される

## ステータス
- **作成日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 低

## 問題説明

`poetry run invoke auth.doctor` を TTY (Windows Terminal / PowerShell など) から実行しても、
診断行に ANSI カラーが付かない。一方で `poetry run python -c "import sys; print(sys.stdout.isatty())"`
は `True` を返す。

### 原因

`fast_domain.invoke.executor.TrackedExecutor.execute()` ([executor.py:85](../../../src/fast_domain/invoke/executor.py#L85)) は
タスク実行を `capture_io(tee=self.enable_message_logging)` で囲む。
`enable_message_logging=True` の経路では [io_capture.py:58](../../../src/fast_domain/invoke/io_capture.py#L58) で

```python
sys.stdout = _Tee(original_stdout, stdout_buffer)
```

と置き換えられる。この `_Tee` ([io_capture.py:22-35](../../../src/fast_domain/invoke/io_capture.py#L22-L35)) は
`write` / `flush` のみを定義しており、`isatty` / `fileno` などの属性は持たない。

色判定は [formatting.py:19-29](../../../src/fast_domain/cli/formatting.py#L19-L29):

```python
def should_use_color(stream: TextIO | None = None, *, color: bool | None = None) -> bool:
    if color is not None:
        return color
    if _truthy_env("FORCE_COLOR") or _truthy_env("CLICOLOR_FORCE"):
        return True
    if os.getenv("NO_COLOR") is not None:
        return False

    target = stream or sys.stdout
    isatty = getattr(target, "isatty", None)
    return bool(isatty and isatty())
```

`target` が `_Tee` の場合 `getattr(target, "isatty", None)` は `None` を返し、
`bool(None and ...) == False` となる。したがって元の `sys.__stdout__` が TTY でも色は無効化される。

`tasks/auth.py:doctor` ([tasks/auth.py:63](../../../src/fast_domain/auth/tasks/auth.py#L63)) は
ユーザーが `--color` / `--no-color` を渡さないとき `should_use_color(color=None)` 相当の
auto-detect 経路を通るため、TrackedExecutor 配下では常に色が消える。

### 影響範囲

- `poetry run invoke auth.doctor` の TTY 自動検出が機能しない
- 同じ `should_use_color()` を使っている将来の invoke タスク全般 (現状 `auth.doctor` のみ)
- `FORCE_COLOR=1` / `CLICOLOR_FORCE=1` / `--color` 指定時は明示的に True 経路に乗るので影響なし

## 期待される動作

- TTY から `poetry run invoke auth.doctor` を実行したとき、`NO_COLOR` 等が無ければ色付きで出力される
- パイプ・リダイレクト時 (`... | tee log.txt`、`... > out.txt`) は従来通り色なし
- API mode (`capture_io(tee=False)`、`service.py:256`) のように `sys.stdout` が `StringIO` になるケースでは
  `StringIO.isatty()` が `False` を返すため変わらず色なし (現状維持)

## 修正方針

`_Tee` に `isatty()` を追加し、`self.original.isatty()` に委譲する。
合わせて、サードパーティが `sys.stdout.fileno()` を要求するケースに備えて `fileno()` も委譲する。

```python
class _Tee:
    def __init__(self, original, buffer: io.StringIO):
        self.original = original
        self.buffer = buffer

    def write(self, data):
        self.original.write(data)
        self.buffer.write(data)

    def flush(self):
        self.original.flush()
        self.buffer.flush()

    def isatty(self) -> bool:
        isatty = getattr(self.original, "isatty", None)
        return bool(isatty and isatty())

    def fileno(self) -> int:
        return self.original.fileno()
```

`__getattr__` で全属性を delegate する案もあるが、

- `write` / `flush` の delegate と非対称になり tee の意味が崩れる
- `BufferedWriter.buffer` 属性経由で `_Tee` を bypass されると capture buffer に記録されない

ため、必要なメソッドだけを明示的に追加する。

## 実装計画

1. `src/fast_domain/invoke/io_capture.py` の `_Tee` に `isatty()` を追加 (必要なら `fileno()` も)
2. `tests/unit_tests/invoke/` 配下に `_Tee.isatty()` の単体テストを追加
   - `original.isatty=True` を返すモック → `_Tee.isatty()` が `True`
   - `original.isatty=False` → `False`
   - `original` が `isatty` を持たない (例: `StringIO`) → `False`
3. `tests/unit_tests/cli/test_formatting.py` に「`capture_io(tee=True)` 内で
   `should_use_color()` が原 stdout の TTY 状態を反映する」回帰テストを追加
4. `docs/guides/auth/README.md` の color 関連記述に変更不要 (動作仕様は変わらず期待通りに動くようになる)

## 完了基準

- TTY 環境で `poetry run invoke auth.doctor` を引数なしで実行したとき、`[ok]` / `[warn]` / `[fail]` / `[hint]`
  にカラーコードが付く (Windows Terminal の `colorama` 互換 / Linux ANSI のいずれでも)
- `... > out.txt` でファイルに出力した場合、生 ANSI コードが含まれない
- 既存の `tests/unit_tests/cli/test_formatting.py` が green
- 新規 `_Tee.isatty()` テストが green

## 関連ドキュメント

- [src/fast_domain/invoke/io_capture.py](../../../src/fast_domain/invoke/io_capture.py)
- [src/fast_domain/invoke/executor.py](../../../src/fast_domain/invoke/executor.py)
- [src/fast_domain/cli/formatting.py](../../../src/fast_domain/cli/formatting.py)
- [src/fast_domain/auth/tasks/auth.py](../../../src/fast_domain/auth/tasks/auth.py)
- [#117 auth JWT 運用タスク](../completed/117_auth_jwt_ops_tasks.md) — `auth.doctor` 導入元
- [#118 auth リファクタリング follow-up](118_auth_refactoring_jwt_ops_followup.md)
