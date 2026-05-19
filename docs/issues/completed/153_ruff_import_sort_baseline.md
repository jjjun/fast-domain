# Issue: ruff import sort baseline を整理する

## ステータス

- **作成日**: 2026-05-19
- **更新日**: 2026-05-19
- **優先度**: 中
- **状態**: 完了

## 問題説明

`uv run ruff check src tests` が `I001 Import block is un-sorted or un-formatted`
で失敗していた。

現在の Ruff 設定は import sort のみを検査する。

```toml
[tool.ruff.lint]
select = ["I"]
```

調査時点の指摘は 201 件で、すべて safe fixable だった。

- `src`: 82 件
- `tests`: 119 件
- 対象ファイル数: 141

## 対応内容

`uv run ruff check --fix src tests` を実行し、import block の並び順と整形を
Ruff の自動修正で統一した。

差分は import sort の機械的変更に限定した。

## 検証

```powershell
uv run ruff check src tests
uv run pytest -v
uv run e2e video --cases all
uv run e2e youtube
uv run e2e all
```

結果:

- `uv run ruff check src tests`: pass
- `uv run pytest -v`: 1098 passed, 11 skipped
- `uv run e2e video --cases all`: pass
- `uv run e2e youtube`: pass
- `uv run e2e all`: pass

## 完了基準

- `uv run ruff check src tests` が成功する
- 差分が import sort の機械的変更に限定されている
- 既存の主要テストが通る

## 関連ドキュメント

- [Testing Guide](../../guides/testing/README.md)
- [Issue #152](./152_adopt_basekit_discovery_utilities.md)
