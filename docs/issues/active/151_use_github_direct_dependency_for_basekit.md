# Issue: basekit dependency を GitHub direct dependency に切り替える

## ステータス

- **作成日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中

## 問題説明

`basekit` 導入時点では、`repom` / `fast-domain` とも local editable path dependency で `basekit` を参照している。

```toml
basekit = { path = "../basekit", editable = true }
basekit = { path = "../../../basekit", editable = true }
```

この方式は monorepo 的な固定配置では便利だが、次の問題がある。

- standalone `projects\repom` clone と `fast-domain/submod/repom` で、`../../../basekit` が別の場所を指す
- ローカルでは junction / symlink のような環境依存の回避策が必要になる
- 他環境で clone したときに、同じ workspace layout を強制してしまう

今回の `basekit` は public GitHub repository として作成済みだが、PyPI 公開や private package index 運用までは行わない。そのため、local path ではなく GitHub direct dependency を使う方針に切り替える。

## 期待される動作

`repom` / `fast-domain` は、ローカル配置に依存せず `basekit` を解決できる。

```toml
basekit = { git = "https://github.com/jjjun/basekit.git", rev = "<commit-sha>" }
```

`rev` は `basekit` の既知の commit SHA に固定する。これにより、再現性を保ちつつ PyPI 公開を避ける。

## 実装計画

1. `basekit` の採用 commit SHA を決める。
   - 現時点の候補: `ca97f2d Initial basekit package`
2. `repom/pyproject.toml` の `[tool.uv.sources] basekit` を path dependency から GitHub direct dependency に変更する。
3. `repom` の `uv.lock` を更新する。
4. `repom` の config hook / logging unit test を実行する。
5. `fast-domain/pyproject.toml` の `[tool.uv.sources] basekit` を path dependency から GitHub direct dependency に変更する。
6. `fast-domain` の `uv.lock` を更新する。
7. `fast-domain` の config hook standalone test を実行する。
8. `fast-domain/submod/repom` を repom 側の変更 commit に更新する。
9. ローカル workaround として作成した junction が不要になることを確認する。

## 完了基準

- `repom` が GitHub direct dependency で `basekit` を解決できる
- `fast-domain` が GitHub direct dependency で `basekit` を解決できる
- standalone `projects\repom` と `fast-domain/submod/repom` のどちらでも追加 junction なしに `uv run pytest tests/unit_tests/test_config_hook.py tests/unit_tests/test_logging.py` が通る
- `fast-domain` で `uv run pytest tests/unit_tests/test_config_hook_standalone.py` が通る
- docs の #149 から local editable path 前提の残作業が消えている

## 注意点

- GitHub direct dependency は PyPI より軽いが、public GitHub repository に依存する。
- `rev` を branch 名ではなく commit SHA に固定し、意図しない更新を避ける。
- 開発中に local `basekit` を使いたい場合は、tracked `pyproject.toml` ではなくローカル override の運用を別途検討する。

## 関連ドキュメント

- [Issue #149](149_extract_shared_infra_to_standalone_package.md)
- [Proposal #027](../../proposals/027_repom_adopt_basekit_shared_infra.md)
- [Proposal #028](../../proposals/028_mine_py_migrate_shared_infra_to_basekit.md)
