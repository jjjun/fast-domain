# Issue: config_hook / logging などの共通基盤を独立パッケージとして公開する

## ステータス

- **作成日**: 2026-05-18
- **更新日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 高
- **状態**: Phase 1 実装済み。残作業は mine-py 反映。

## 背景

`Config` 基底クラス、`CONFIG_HOOK` loader、日次ログ handler などの「ドメインに依存しない共通基盤」は、これまで `repom` リポジトリ内に同居していた。

しかし `repom` の本来の責務は repository pattern / ORM utility であり、config hook や logging helper は SQLAlchemy や repository pattern に依存しない薄い共通基盤である。そのため、これらを standalone package として切り出し、`repom` / `fast-domain` / `mine-py` から共通利用できる形にする。

## 決定事項

- package / GitHub repository 名は `basekit` とする。
- repository は public とする。
- GitHub repository: `https://github.com/jjjun/basekit.git`
- workspace 配置: `C:\Users\jj\Desktop\workspace_main\projects\basekit`
- Python import root: `basekit`
- PyPI 公開、release policy、README / guide の追加整備は現時点では行わない。
- `basekit` dependency は GitHub direct dependency とし、commit SHA に固定する。

## 進捗チェックリスト

- [x] package / repository 名を `basekit` に決定
- [x] `basekit` repository を public で作成
- [x] `basekit` の初期 package scaffold を作成
- [x] `Config` / `CONFIG_HOOK` loader を `basekit.config_hook` に移設
- [x] 日次ログ handler / logging setup helper を `basekit.logging` に移設
- [x] `repom` 内部の config hook import を `basekit.config_hook` 直接利用に変更
- [x] `repom._.config_hook` 互換 re-export を削除
- [x] `repom.logging` を `basekit.logging` 利用の互換 wrapper に変更
- [x] `repom` PR #28 を作成して merge
- [x] `fast-domain` の `FastDomainConfig` を `basekit.config_hook.Config` 直接利用に変更
- [x] `fast-domain/submod/repom` を repom merge commit `ad44f96` に更新
- [x] repom / mine-py 向け proposal を起票
- [x] PyPI 公開、release policy、README / guide の追加整備は今回行わないと決定
- [x] local editable path dependency を GitHub direct dependency に置き換える
  - 詳細: [#151](../completed/151_use_github_direct_dependency_for_basekit.md)
- [x] fast-domain の logging import 方針を整理する
  - 詳細: [#150](../completed/150_migrate_fast_domain_logging_to_basekit.md)
- [ ] mine-py に `basekit` を導入する
  - 詳細: [Proposal #028](../../proposals/028_mine_py_migrate_shared_infra_to_basekit.md)

## 実装済み詳細

### basekit

`basekit` repository を作成し、初期 package を push 済み。

- commit: `ca97f2d Initial basekit package`
- `basekit.config_hook`
  - `Config`
  - `ConfigHookLoadError`
  - `load_hook_function`
  - `get_config_from_hook`
- `basekit.logging`
  - `DateNamedDailyFileHandler`
  - `make_timed_rotating_handler`
  - `configure_default_logging`
  - `configure_sqlalchemy_logging`
  - `get_logger`

### repom

`basekit` 採用 PR と GitHub direct dependency 採用 PR を merge 済み。

- PR #28: `https://github.com/jjjun/repom/pull/28`
  - commit: `aa16507 Use basekit for shared config and logging`
  - merge commit: `ad44f96 Merge pull request #28 from jjjun/codex/basekit-integration`
- PR #29: `https://github.com/jjjun/repom/pull/29`
  - commit: `3a1fc91 Use GitHub source for basekit dependency`
  - merge commit: `856f26b Merge pull request #29 from jjjun/codex/basekit-git-dependency`
- config hook は `basekit.config_hook` を直接利用する
- `repom._.config_hook` 互換 re-export は削除済み
- `repom.logging` は `basekit.logging` を利用する互換 wrapper に変更
- `repom` 自身は引き続き `repom.logging.get_logger` を公開する
- `basekit` は GitHub direct dependency で解決する
- implementation commit: `13920d4 Use basekit config hook directly`
- docs commit: `199e63c Update config hook documentation for basekit`

### fast-domain

`basekit` 採用と GitHub direct dependency 化を `main` に反映済み。

- commit: `006c75f Adopt basekit shared config dependency`
- `FastDomainConfig` は `basekit.config_hook.Config` を直接継承する
- `get_config_from_hook` を `basekit.config_hook` から直接 import する
- `submod/repom` は repom merge commit `856f26b` を参照する
- `basekit` は GitHub direct dependency で解決する
- logging は `basekit.logging.get_logger` を直接利用する
- fast-domain 内部コードは `repom.logging.get_logger` を直接利用しない

## 検証済み

```bash
# basekit
uv run pytest
uv run ruff check src tests

# repom
uv run pytest tests/unit_tests/test_config_hook.py tests/unit_tests/test_logging.py
uv run ruff check repom/config.py repom/logging.py tests/unit_tests/test_config_hook.py

# fast-domain
uv run pytest tests/unit_tests/test_config_hook_standalone.py
uv run pytest tests/unit_tests/test_config_hook_standalone.py tests/unit_tests/test_routes.py
uv run ruff check src/fast_domain/config.py tests/unit_tests/test_config_hook_standalone.py
uv run ruff check src/fast_domain/__init__.py src/fast_domain/routes.py src/fast_domain/invoke/api/routes.py src/fast_domain/invoke/registry.py src/fast_domain/invoke/service.py src/fast_domain/info/service.py tests/unit_tests/test_config_hook_standalone.py

# fast-domain/submod/repom
PYTHON_DOTENV_DISABLED=1 uv run --project . --no-env-file pytest tests/unit_tests/test_config_hook.py tests/unit_tests/test_logging.py
```

assets / YouTube / asset purge / video verification / ffprobe / yt-dlp 周辺の変更ではないため、runtime E2E は今回の検証対象外。

## 残作業

1. `mine-py` に `basekit` を導入する。
   - config hook 系の import を `basekit.config_hook` に寄せる
   - logging 系の import を `repom.logging` から段階的に移行する

## 関連 proposal

- [Proposal #027: repom adopt basekit shared infra](../../proposals/027_repom_adopt_basekit_shared_infra.md)
- [Proposal #028: mine-py migrate shared infra to basekit](../../proposals/028_mine_py_migrate_shared_infra_to_basekit.md)

## 関連 issue

- [#150: fast-domain logging import を basekit 前提で整理する](../completed/150_migrate_fast_domain_logging_to_basekit.md)
- [#151: basekit dependency を GitHub direct dependency に切り替える](../completed/151_use_github_direct_dependency_for_basekit.md)
- [#114 repom logging handler migration](../completed/114_repom_logging_migration.md)
- [#115 remove fast-domain logging wrapper](../completed/115_remove_fast_domain_logging_wrapper.md)
- [#137 Config 基底クラスを repom 側に一本化する](../completed/137_consolidate_config_base_class_into_repom.md)

## 完了メモ

- **完了日**: 2026-05-19
- `basekit` repository 作成、`basekit.config_hook` / `basekit.logging` 移設、GitHub direct dependency 化は完了済み。
- repom 側の basekit 採用と config hook / logging 整理は完了済み。
- fast-domain 側の basekit 採用は #150 / #151 / #152 で完了済み。
- mine-py 側の basekit 導入と config hook / logging 移行は `mine-py` commit `3d999941 Migrate shared config and logging to basekit` で完了済み。
- `mine-py/src` / `mine-py/tests` に `repom.logging` / `repom._.config_hook` の実装参照が残っていないことを確認済み。
- `mine-py/submod/fast-domain` と `mine-py/submod/fast-domain/submod/repom` は dirty ではなく、再現可能な submodule 状態であることを確認済み。
- proposal #028 / #030 は履歴文書として残るが、#149 の完了条件を阻害しない。
