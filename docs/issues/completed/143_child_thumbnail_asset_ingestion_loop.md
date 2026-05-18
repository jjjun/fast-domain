# Issue: child thumbnail asset ingestion loop を fast-domain assets に追加する

## ステータス
- **作成日**: 2026-05-18
- **完了日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中

## 取り込み判断
mine-py proposal #052 は fast-domain に取り込む価値がある。

#139 では `asset_link_lifecycle` と `sync_role_asset_links` を追加したが、mine-py 側に残る `sync_child_thumbnail_asset_links` はまだ fast-domain に移せていない。この helper は record / link model / status 値を callback で受け取る汎用 loop であり、child record の意味自体は caller 側に残せる。

そのため、既存 `fast_domain.assets.services.asset_ingestion_loops` に追加するのが自然。

## 問題説明
mine-py では ani_dani / ani_niconico の child record thumbnail 同期で `sync_child_thumbnail_asset_links` を使っている。

主な責務:

- child record ごとに source URL を取得する
- URL が空または invalid の場合、既存 link を missing として扱い、record status を更新する
- 同じ URL の active link がある場合、link を seen として更新する
- 新しい URL の場合、image asset を取り込み、link を作成または更新する
- 同じ child record に紐づく古い URL link を missing として扱う
- 変更があった場合に `session.flush()` する

現在 fast-domain 側には `sync_role_asset_links` はあるが、child record 単位の thumbnail loop がないため、mine-py proposal #051 の migration が中途半端になる。

## 期待される動作
`fast_domain.assets.services.asset_ingestion_loops` に `sync_child_thumbnail_asset_links` を追加する。

候補 API:

```python
SourceUrlGetter = Callable[[Any], str]
StatusSetter = Callable[[Any, str], None]


def sync_child_thumbnail_asset_links(
    *,
    session: Any,
    records: list[Any],
    existing_links: list[Any],
    parent_id_attr: str,
    get_source_url: SourceUrlGetter,
    set_status: StatusSetter,
    make_link: AssetLinkFactory,
    role: Any,
    ingest_image: AssetIngestor,
    is_valid_url: Callable[[str], bool],
    status_empty: str,
    status_missing: str,
    status_ready: str,
    failure_label: FailureLabelFactory | None = None,
    on_ingest_error: ServiceErrorHandler | None = None,
) -> dict[str, int]: ...
```

実装方針:

- `mark_link_seen` / `mark_link_missing` / `has_active_asset` は既存 lifecycle helper を使う
- status 値の意味は fast-domain 側で定義せず、caller が渡した値をそのまま使う
- record / link model の型は固定しない
- transaction boundary は caller 側に残し、helper は必要時に `session.flush()` する
- 戻り値は `{"created_or_updated": int, "soft_deleted": int}` とする

## 実装計画
1. mine-py の `sync_child_thumbnail_asset_links` 現行実装を確認する。
2. fast-domain の `asset_ingestion_loops.py` に callback based helper と type alias を追加する。
3. `sync_role_asset_links` と共通化できる `_upsert_asset_link` は再利用する。
4. unit test を追加する。
   - valid URL で新規 link 作成
   - 同一 URL の active link は seen 更新
   - 空 URL は `status_empty`
   - invalid URL は `status_missing`
   - ingest `ServiceError` は handler があれば握って missing
   - 同じ child record の古い URL link は missing
   - 変更時のみ `session.flush()`
5. assets guide / issue #139 の関連箇所を必要に応じて更新する。

## 完了基準
- [x] `sync_child_thumbnail_asset_links` が fast-domain assets から import できる
- [x] helper が mine-py 固有 record / status enum / role 名に依存していない
- [x] seen / missing / status update / ingest error handling が unit test で検証されている
- [x] mine-py 側で `anime_shared.services.asset_ingestion_loops` を完全に fast-domain import へ置き換え可能になる

## 実装結果
- `src/fast_domain/assets/services/asset_ingestion_loops.py` に `sync_child_thumbnail_asset_links` を追加した。
- `fast_domain.assets.services` から export した。
- `docs/guides/assets/api_and_lifecycle.md` に helper を追記した。
- `tests/unit_tests/assets/test_asset_link_lifecycle.py` に child thumbnail loop の coverage を追加した。

## 関連ドキュメント
- `src/fast_domain/assets/services/asset_ingestion_loops.py`
- `src/fast_domain/assets/services/asset_link_lifecycle.py`
- `docs/issues/completed/139_image_asset_link_lifecycle_helpers.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/052_fast_domain_child_thumbnail_asset_ingestion_loop.md`
