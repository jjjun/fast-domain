# Issue: config_hook / logging などの共通基盤を独立パッケージとして公開する

## ステータス

- **作成日**: 2026-05-18
- **更新日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 高
- **状態**: Phase 1 実装済み、依存形態と downstream 反映の整理待ち

## 背景

`Config` 基底クラス、`CONFIG_HOOK` ローダ、日次ログ handler などの「ドメインに依存しない共通基盤」は、これまで `repom` リポジトリ内に同居していた。

しかし `repom` の本来の責務は repository pattern / ORM utility であり、config hook や logging helper は SQLAlchemy や repository pattern に依存しない低レイヤーの共通基盤である。そのため、これらを standalone package として切り出し、`repom` / `fast-domain` / `mine-py` から共通利用できる形にする。

## 決定事項

- 新しい package / GitHub repository 名は `basekit` とする。
- repository は public とする。
- GitHub repository: `https://github.com/jjjun/basekit.git`
- workspace 配置: `C:\Users\jj\Desktop\workspace_main\projects\basekit`
- Python import root: `basekit`
- 当初の依存形態は local editable path dependency とした。
- ただし standalone `repom` clone と `fast-domain/submod/repom` で相対 path が変わるため、今後は GitHub direct dependency へ切り替える。
- PyPI 公開、release policy、README / guide の追加整備は現時点では行わない。

## 進捗チェックリスト

- [x] package / repository 名を `basekit` に決定
- [x] `basekit` repository を public で作成
- [x] `basekit` の初期 package scaffold を作成
- [x] `Config` / `CONFIG_HOOK` loader を `basekit.config_hook` に移設
- [x] 日次ログ handler / logging setup helper を `basekit.logging` に移設
- [x] `repom._.config_hook` を `basekit.config_hook` の互換 re-export に変更
- [x] `repom.logging` を `basekit.logging` 利用の互換 wrapper に変更
- [x] `repom` PR #28 を作成し merge
- [x] `fast-domain` の `FastDomainConfig` を `basekit.config_hook.Config` 直接利用に変更
- [x] `fast-domain/submod/repom` を repom merge commit `ad44f96` に更新
- [x] repom / mine-py 向け proposal を起票
- [x] PyPI 公開、release policy、README / guide の追加整備は今回行わないと決定
- [ ] local editable path dependency を GitHub direct dependency に置き換える（Issue #151）
- [ ] fast-domain の logging import 方針を整理する（Issue #150）
- [ ] mine-py に `basekit` を導入する（Proposal #028）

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

`codex/basekit-integration` branch の `basekit` 採用 PR を merge 済み。

- commit: `aa16507 Use basekit for shared config and logging`
- merge commit: `ad44f96 Merge pull request #28 from jjjun/codex/basekit-integration`
- PR: `https://github.com/jjjun/repom/pull/28`（merged）
- `repom._.config_hook` は `basekit.config_hook` の互換 re-export に変更
- `repom.logging` は `basekit.logging` を利用する互換 wrapper に変更
- `repom` 自身は引き続き `repom.logging.get_logger` を公開する

### fast-domain

`main` に `basekit` 依存を push 済み。

- commit: `006c75f Adopt basekit shared config dependency`
- `FastDomainConfig` は `basekit.config_hook.Config` を直接継承する
- `get_config_from_hook` も `basekit.config_hook` から直接 import する
- `submod/repom` は repom merge commit `ad44f96` を参照する

## 検証済み

```bash
# basekit
uv run pytest
uv run ruff check src tests

# repom
uv run pytest tests/unit_tests/test_config_hook.py tests/unit_tests/test_logging.py
uv run ruff check repom/_/config_hook.py repom/logging.py

# fast-domain
uv run pytest tests/unit_tests/test_config_hook_standalone.py
uv run ruff check src/fast_domain/config.py tests/unit_tests/test_config_hook_standalone.py
```

assets / YouTube / asset purge / video verification / ffprobe / yt-dlp 周辺の変更ではないため、runtime E2E は今回の検証対象外。

## 残作業

1. local editable path dependency を GitHub direct dependency に置き換える。
   - `basekit = { git = "https://github.com/jjjun/basekit.git", rev = "<commit-sha>" }`
   - 詳細は [#151](151_use_github_direct_dependency_for_basekit.md) で扱う
2. `fast-domain` 内の `from repom.logging import get_logger` をどう扱うか決める。
   - 短期: `repom.logging` 互換 wrapper のまま維持
   - 中期: `basekit.logging` 直利用、または `fast_domain` 側 wrapper を再設計
3. `mine-py` に `basekit` を導入する。
   - config hook 系の import を `basekit.config_hook` に寄せる
   - logging 系の import を `repom.logging` から段階的に移行する
4. `basekit` の PyPI 公開、release policy、README / guide の追加整備は今回の作業対象外とする。

## 関連 proposal

- [Proposal #027: repom adopt basekit shared infra](../../proposals/027_repom_adopt_basekit_shared_infra.md)
- [Proposal #028: mine-py migrate shared infra to basekit](../../proposals/028_mine_py_migrate_shared_infra_to_basekit.md)

## 関連 issue

- [#150: fast-domain logging import を basekit 前提で整理する](150_migrate_fast_domain_logging_to_basekit.md)
- [#151: basekit dependency を GitHub direct dependency に切り替える](151_use_github_direct_dependency_for_basekit.md)
- [#114 repom logging handler migration](../completed/114_repom_logging_migration.md)
- [#115 remove fast-domain logging wrapper](../completed/115_remove_fast_domain_logging_wrapper.md)
- [#137 Config 基底クラスを repom 側に一本化する](../completed/137_consolidate_config_base_class_into_repom.md)
