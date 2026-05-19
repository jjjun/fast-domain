# Issue: ruff import sort baseline を整理する

## ステータス

- **作成日**: 2026-05-19
- **優先度**: 中
- **複雑度**: 中

## 問題説明

`uv run ruff check src tests` が `I001 Import block is un-sorted or un-formatted` で失敗する。

現在の ruff 設定は import sort のみを検査する。

```toml
[tool.ruff.lint]
select = ["I"]
```

調査時点の指摘は 201 件で、すべて safe fixable。

- `src`: 82 件
- `tests`: 119 件
- 対象ファイル数: 141
- 今回の basekit discovery 移行で変更したファイル上の指摘: 0 件
- HEAD の一時 worktree での作業前 baseline: 204 件

このため、今回の移行作業で新規発生した問題ではなく、既存の import sort baseline が未整備な状態と判断する。

## 期待される動作

`uv run ruff check src tests` がリポジトリ全体で成功する。

## 実装計画

1. `uv run ruff check --fix src tests` の差分を専用作業として作成する
2. import 並び替え以外の意味的差分が混入していないことを確認する
3. 主要テストを実行する
4. `uv run ruff check src tests` を再実行して成功を確認する

## 完了基準

- `uv run ruff check src tests` が成功する
- 差分が import sort の機械的変更に限定されている
- 既存の主要テストが通る

## 関連ドキュメント

- [Testing Guide](../../guides/testing/README.md)
- [Issue #152](../completed/152_adopt_basekit_discovery_utilities.md)
