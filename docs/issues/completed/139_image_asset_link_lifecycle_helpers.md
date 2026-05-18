# Issue: image asset link lifecycle helper を fast-domain assets に追加する

## ステータス
- **作成日**: 2026-05-18
- **完了日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 高

## 取り込み判断
mine-py proposal #049 は、範囲を絞れば fast-domain に取り込む価値がある。

`docs/guides/assets/README.md` では project-specific relation semantics は fast-domain の責務外である。ただし、外部 URL から image asset を作成し、link row の `first_seen_at` / `last_seen_at` / `last_missing_at` / `is_current_source` / `selection_score` を更新する流れは、domain 固有というより external source image link の汎用 lifecycle である。

fast-domain 側では、role の意味、child record の更新、domain 固有の優先順位は持たず、callback と model contract を受け取る lifecycle helper として提供するのが妥当。

## 問題説明
mine-py の `src/domains/anime_shared/services/asset_link_lifecycle.py` と `asset_ingestion_loops.py` に、外部 URL 由来の image asset link lifecycle helper がある。

現在の問題:

- anime 以外の domain でも使える lifecycle が `anime_shared` に閉じている
- link scoring、missing mark、source から復活した link の扱いが project ごとに重複しやすい
- external URL ingestion 失敗時の link 更新方針が drift しやすい
- `SyncAssetIngestionService.create_or_link_image_from_url(...)` と近い責務の orchestration が downstream project に残っている

## 期待される動作
fast-domain assets に、image asset link lifecycle helper を追加する。

候補配置:

```text
src/fast_domain/assets/services/asset_link_lifecycle.py
src/fast_domain/assets/services/asset_ingestion_loops.py
```

候補 API:

```python
def asset_quality_score(asset: Any) -> float: ...

def score_asset_link(
    *,
    asset: Any,
    is_current_source: bool,
    is_preferred: bool = False,
) -> float: ...

def has_active_asset(link: Any) -> bool: ...

def mark_link_seen(
    link: Any,
    *,
    asset: Any,
    now: datetime,
    display_order: int | None = None,
) -> None: ...

def mark_link_missing(link: Any, *, now: datetime) -> bool: ...
```

ingestion loop は callback based API として開始する。

```python
def sync_role_asset_links(
    *,
    session: Any,
    parent_id: int,
    roles_and_urls: list[tuple[Any, str]],
    existing_links: list[Any],
    make_link: Callable[[int, int, Any, str], Any],
    ingest_image: Callable[[str], Any],
    is_valid_url: Callable[[str], bool],
    ...
) -> dict[str, int]: ...
```

## 実装計画
1. mine-py の lifecycle / ingestion loop 実装を確認し、fast-domain に移す汎用処理と project 側に残す callback を分離する。
2. link model contract を明文化する。
   - `asset_item_id`
   - `role`
   - `source_url`
   - `first_seen_at`
   - `last_seen_at`
   - `last_missing_at`
   - `is_current_source`
   - `selection_score`
   - `is_preferred`
   - soft delete 相当の field
3. lifecycle の pure helper を先に追加し、unit test で score / seen / missing / restore 相当の挙動を固定する。
4. `SyncAssetIngestionService` と接続可能な callback based ingestion loop を追加する。
5. guide に「fast-domain は lifecycle helper を提供し、role policy と child record 同期は consumer project が持つ」ことを明記する。

## 完了基準
- [x] fast-domain に image asset link lifecycle helper が追加されている
- [x] helper が anime 固有の role 名、parent model、child record に依存していない
- [x] seen / missing / restored current source / scoring の挙動が unit test で検証されている
- [x] external URL ingestion failure 時の戻り値または stats contract が定義されている
- [x] mine-py 側が `anime_shared` lifecycle helper から置き換え可能な API になっている

## 実装結果
- `src/fast_domain/assets/services/asset_link_lifecycle.py` を追加した。
- `src/fast_domain/assets/services/asset_ingestion_loops.py` を追加した。
- `fast_domain.assets.services` から lifecycle helper と `sync_role_asset_links` を export した。
- `tests/unit_tests/assets/test_asset_link_lifecycle.py` を追加した。

## 関連ドキュメント
- `docs/guides/assets/README.md`
- `docs/guides/testing/README.md`
- `docs/guides/testing/assets_testing.md`
- `src/fast_domain/assets/services/sync_asset_ingestion_service.py`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/049_fast_domain_image_asset_link_lifecycle.md`
