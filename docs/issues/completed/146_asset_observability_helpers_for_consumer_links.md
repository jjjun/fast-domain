# Issue: consumer asset link 向け observability helper を追加する

## ステータス
- **作成日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中

## 問題説明
mine-py の複数 domain で、外部 URL と fast-domain asset link の状態を突き合わせる処理が重複している。

代表例:

- 観測 URL の trim / 空値除外 / 重複除去
- HTTP URL 判定
- live な project-side asset link から `source_url` を集める処理
- `empty` / `ready` / `missing` の thumbnail status 判定
- 親レコードの ready / missing count と child status の再計算

fast-domain は generic asset と consumer project の asset link helper を既に持っているため、link の生存判定や URL/status 判定の pure helper は fast-domain 側に集約する価値がある。一方で、project-specific relation semantics や child-record synchronization は assets guide の責務外であり、domain 固有 wrapper として consumer project 側に残す必要がある。

## 期待される動作
fast-domain に consumer project から再利用できる asset observability helper を追加する。

想定する公開先:

- `fast_domain.assets.observability`

想定する helper:

- `is_valid_http_url(url: str | None) -> bool`
- `normalize_observed_urls(values: Iterable[Any], *, require_http: bool = False) -> list[str]`
- `live_asset_source_urls(asset_links: Iterable[Any] | None) -> set[str]`
- `determine_thumbnail_status(source_url: str | None, live_source_urls: set[str]) -> str`
- 必要に応じて、親 count と child status を属性名指定で更新する thin helper

status 定数は `"empty"`, `"ready"`, `"missing"` を fast-domain 側で提供する。ただし domain 固有 enum / role / relation traversal は fast-domain に持ち込まない。

## 実装計画
1. `docs/guides/assets/README.md` と `docs/guides/testing/assets_testing.md` に照らして、fast-domain が所有する helper 範囲を確定する。
2. `src/fast_domain/assets/observability.py` を追加し、DB 非依存の pure helper として実装する。
3. `live_asset_source_urls()` は既存 asset link helper の soft delete / current source / linked asset item の判定と整合させる。
4. `refresh_*` 系 helper を入れる場合は、domain 固有 child traversal を受け取った `Iterable` と属性名だけで処理し、project 固有 role は扱わない。
5. unit test を `tests/unit_tests/assets/` に追加する。
6. assets guide に consumer project 向けの利用方針を追記する。

## 完了基準
- mine-py の `ani_dani` / `ani_niconico` の重複 helper を置き換えられる public helper がある。
- fast-domain 側の helper は DB session や project model class に依存しない。
- project 固有の role 解決、URL 抽出、relation traversal は fast-domain に混入していない。
- URL 正規化、live source 抽出、status 判定、count 更新の unit test がある。
- `uv run pytest tests/unit_tests/assets --no-cov` が通る。

## 関連ドキュメント
- `docs/guides/assets/README.md`
- `docs/guides/testing/assets_testing.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/046_fast_domain_asset_observability_helpers.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/ani_dani/services/ani_dani_asset_observability.py`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/ani_niconico/services/ani_niconico_asset_observability.py`
- `src/fast_domain/assets/repositories/asset_link_helpers.py`
- `src/fast_domain/assets/services/asset_link_lifecycle.py`
