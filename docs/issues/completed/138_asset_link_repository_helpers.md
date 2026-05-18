# Issue: asset link repository helper を fast-domain assets に追加する

## ステータス
- **作成日**: 2026-05-18
- **完了日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中

## 取り込み判断
mine-py proposal #048 は fast-domain に取り込む価値がある。

`docs/guides/assets/README.md` では、fast-domain assets は project-specific relation semantics を所有しない。一方で、asset link model が project ごとに持つ parent column / `asset_item_id` / `role` / soft delete 判定を使った repository query は、relation の意味ではなく、汎用的な link row 操作である。

そのため、fast-domain 側では特定 domain の role 名や parent model は持たず、link model と parent column 名を caller が渡す helper として提供する。

## 問題説明
mine-py の `src/domains/anime_shared/repositories/asset_link_helpers.py` に、generic asset link model 向けの query helper がまとまっている。

現在の問題:

- helper が `anime_shared` 配下にあるため、anime 以外の domain から再利用しにくい
- parent column 名だけが異なる link model で同種の query が繰り返される
- role ごとの map 作成、parent ids 一括取得、soft delete 除外が project 側で重複する
- generic assets feature に近い repository helper が downstream project に閉じている

## 期待される動作
fast-domain assets に、domain semantics を持たない asset link repository helper を追加する。

候補配置:

```text
src/fast_domain/assets/repositories/asset_link_helpers.py
```

候補 API:

```python
def build_asset_link_filters(
    *,
    model: type[Any],
    params: Any | None,
    parent_param_name: str,
    parent_column_name: str,
) -> list[Any]: ...

def find_asset_link_by_parent_and_role(
    repo: Any,
    *,
    parent_column_name: str,
    parent_id: int,
    role: Any,
    include_deleted: bool = False,
) -> Any | None: ...

def find_asset_link_map_by_parent_id(
    repo: Any,
    *,
    parent_column_name: str,
    parent_id: int,
    include_deleted: bool = False,
) -> dict[Any, Any]: ...

def find_asset_link_map_by_parent_ids_and_role(
    repo: Any,
    *,
    parent_column_name: str,
    parent_ids: list[int],
    role: Any,
    include_deleted: bool = False,
) -> dict[int, Any]: ...

def bulk_delete_asset_links_by_parent_ids(
    repo: Any,
    *,
    parent_column_name: str,
    parent_ids: list[int],
) -> int: ...
```

## 実装計画
1. mine-py の `asset_link_helpers.py` を現行実装として確認し、fast-domain に持ち込むべき最小 API を確定する。
2. helper が前提にする link model contract を明文化する。
   - parent id column を持つ
   - `asset_item_id` を持つ
   - `role` を持つ
   - `deleted_at` などの soft delete 判定を持つ場合に除外できる
3. `src/fast_domain/assets/repositories/asset_link_helpers.py` を追加する。
4. unit test を追加し、異なる parent column 名、role map、include_deleted、空 parent ids を検証する。
5. assets guide に consumer project 向けの使用方針を追記する。

## 完了基準
- [x] fast-domain に generic asset link repository helper が追加されている
- [x] project-specific role 名や parent model に依存していない
- [x] parent column 名を変えて同一 helper を利用できる
- [x] soft delete 除外と include_deleted の挙動がテストされている
- [x] mine-py 側が `anime_shared` 固有 helper から置き換え可能な API になっている

## 実装結果
- `src/fast_domain/assets/repositories/asset_link_helpers.py` を追加した。
- `fast_domain.assets.repositories` から helper を export した。
- `tests/unit_tests/assets/test_asset_link_helpers.py` を追加した。

## 関連ドキュメント
- `docs/guides/assets/README.md`
- `docs/guides/testing/README.md`
- `docs/guides/testing/assets_testing.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/048_fast_domain_asset_link_repository_helpers.md`
