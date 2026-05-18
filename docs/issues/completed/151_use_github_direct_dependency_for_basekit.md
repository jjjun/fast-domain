# Issue: basekit dependency を GitHub direct dependency に切り替える

## ステータス

- **作成日**: 2026-05-18
- **更新日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中
- **状態**: 実装済み

## 問題

`basekit` 導入直後は、`repom` / `fast-domain` とも local editable path dependency で `basekit` を参照していた。

```toml
basekit = { path = "../basekit", editable = true }
basekit = { path = "../../../basekit", editable = true }
```

この方式は local workspace では扱いやすいが、standalone `projects\repom` clone と `fast-domain/submod/repom` で相対 path が変わるため、junction / symlink のような環境依存の回避策が必要になる。

`basekit` は public GitHub repository として作成済みだが、PyPI 公開は現時点の作業対象外とする。そのため、local path ではなく GitHub direct dependency に切り替える。

## 方針

`repom` / `fast-domain` は、次の形で `basekit` を解決する。

```toml
basekit = { git = "https://github.com/jjjun/basekit.git", rev = "ca97f2dba52120fa28c543678830d69b9ee608d9" }
```

`rev` は `basekit` の既知 commit SHA に固定する。これにより再現性を保ちつつ、PyPI 公開なしで local layout 依存をなくす。

## 実装チェックリスト

- [x] `basekit` の採用 commit SHA を決める
  - `ca97f2dba52120fa28c543678830d69b9ee608d9`
- [x] standalone `repom/pyproject.toml` の `[tool.uv.sources] basekit` を GitHub direct dependency に変更する
- [x] standalone `repom/uv.lock` を更新する
- [x] standalone `repom` の config hook / logging unit test を実行する
- [x] standalone `repom` の変更を PR 化して merge する
  - PR: https://github.com/jjjun/repom/pull/29
  - merge commit: `856f26bd1673d0611d5290dc5c1ab140822d728f`
- [x] `fast-domain/pyproject.toml` の `[tool.uv.sources] basekit` を GitHub direct dependency に変更する
- [x] `fast-domain/uv.lock` を更新する
- [x] `fast-domain/submod/repom` を repom merge commit `856f26bd1673d0611d5290dc5c1ab140822d728f` に更新する
- [x] `fast-domain` の config hook standalone test を実行する
- [x] `fast-domain/submod/repom` の config hook / logging unit test を実行する
- [x] local workaround として作成した `C:\Users\jj\Desktop\basekit` junction が不要になったことを確認する

## 検証

```powershell
# standalone repom
uv run pytest tests/unit_tests/test_config_hook.py tests/unit_tests/test_logging.py

# fast-domain
uv run pytest tests/unit_tests/test_config_hook_standalone.py

# fast-domain/submod/repom
$env:PYTHON_DOTENV_DISABLED='1'
uv run --project . --no-env-file pytest tests/unit_tests/test_config_hook.py tests/unit_tests/test_logging.py

# local workaround がないこと
Test-Path C:\Users\jj\Desktop\basekit
```

`fast-domain/submod/repom` の単体検証では、`basekit.config_hook` が `python-dotenv` 経由で上位の `fast-domain/.env` を拾うため、standalone repom として検証する場合は `PYTHON_DOTENV_DISABLED=1` を指定する。

## 完了条件

- [x] `repom` が GitHub direct dependency で `basekit` を解決できる
- [x] `fast-domain` が GitHub direct dependency で `basekit` を解決できる
- [x] standalone `projects\repom` と `fast-domain/submod/repom` のどちらでも追加 junction なしで config hook / logging tests が通る
- [x] `fast-domain` で config hook standalone test が通る
- [x] docs の #149 から local editable path 前提の残作業が消えている

## 注意点

- GitHub direct dependency は public GitHub repository に依存する。
- `rev` は branch 名ではなく commit SHA に固定し、意図しない更新を避ける。
- 開発中に local `basekit` を使いたい場合は、tracked `pyproject.toml` ではなく local override の運用を別途検討する。

## 関連ドキュメント

- [Issue #149](../active/149_extract_shared_infra_to_standalone_package.md)
- [Proposal #027](../../proposals/027_repom_adopt_basekit_shared_infra.md)
- [Proposal #028](../../proposals/028_mine_py_migrate_shared_infra_to_basekit.md)
