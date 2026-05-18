# Issue: asset link cleanup registry を fast-domain assets に追加する

## ステータス
- **作成日**: 2026-05-18
- **完了日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 高

## 取り込み判断
mine-py proposal #047 は、責務分界を守る前提で fast-domain に取り込む価値がある。

`docs/guides/assets/README.md` では project-specific relation semantics と cleanup implementation は fast-domain の責務外である。一方で、project-owned link model を登録し、asset soft delete / purge 時に `asset_item_id` で bulk update / bulk delete する dispatch 機構は、role の意味や relation semantics ではなく、generic asset lifecycle の周辺 helper として扱える。

fast-domain 側では、link model の意味や domain 固有 cleanup は持たず、登録済み model に対する汎用 dispatcher として提供する。

## 問題説明
mine-py では、generic `AssetItemModel` を複数 domain の link model から参照している。asset soft delete / purge 時には、project-side relation を soft delete または hard delete する必要がある。

現在の問題:

- domain ごとに cleanup service / purge service / config hook import が増える
- soft delete が ORM load と row ごとの `soft_delete()` になりやすく、link 数が多い asset で負荷が高い
- relation cleanup の呼び出しが project 側へ散っている
- fast-domain 側には `soft_delete_relation_cleanup` / `purge_relation_cleanup` hook があるが、複数 link model を登録・dispatch する標準 helper がない

## 期待される動作
fast-domain assets に asset link cleanup registry / dispatcher を追加する。

候補 API:

```python
class AssetLinkRegistry:
    def register(
        self,
        model: type[Any],
        *,
        asset_fk: str = "asset_item_id",
    ) -> None: ...

    def soft_delete_for_asset(self, session: Session, asset_id: int) -> int: ...

    async def async_soft_delete_for_asset(
        self,
        session: AsyncSession,
        asset_id: int,
    ) -> int: ...

    def purge_for_asset(self, session: Session, asset_id: int) -> int: ...
```

想定挙動:

- `register()` された model を対象に dispatch する
- soft delete 対応 model は bulk update を使う
  - 例: `UPDATE ... SET deleted_at = now() WHERE asset_item_id = :id AND deleted_at IS NULL`
- purge は bulk delete を使う
  - 例: `DELETE FROM ... WHERE asset_item_id = :id`
- 影響行数を返す
- transaction boundary は caller が管理し、registry は flush までに留める
- global registry と明示 instance の両方を検討する

## 実装計画
1. 既存の `soft_delete_relation_cleanup` / `purge_relation_cleanup` hook と `AssetPurgeService` / `AsyncAssetDeleteService` の contract を確認する。
2. link model contract を決める。
   - asset foreign key column 名
   - `deleted_at` または soft delete 相当 field
   - sync / async session 対応
3. `AssetLinkRegistry` と default registry の配置を決める。
4. sync purge と async soft delete の bulk 実装を追加する。
5. config hook から registry dispatcher を既存 cleanup hook に接続できる helper を用意するか検討する。
6. 複数 model 登録、未登録、空 registry、bulk update/delete の unit test を追加する。
7. assets guide に「relation semantics は project、登録・dispatch helper は fast-domain」の責務分界を追記する。

## 完了基準
- [x] 複数 project-owned link model を registry に登録できる
- [x] asset id を指定して登録済み link model を一括 soft delete / purge できる
- [x] sync / async session の必要範囲が定義されている
- [x] 影響行数が返る
- [x] 既存 cleanup hook と併用または置換できる導線がある
- [x] mine-py 側の domain ごとの cleanup / purge service を削減できる

## 実装結果
- `src/fast_domain/assets/cleanup.py` を追加した。
- `AssetLinkRegistry` と default `asset_link_registry` を追加した。
- sync `soft_delete_for_asset` / async `async_soft_delete_for_asset` / sync `purge_for_asset` を追加した。
- `docs/guides/assets/configuration.md` に cleanup hook から registry を使う例を追記した。
- `tests/unit_tests/assets/test_asset_link_cleanup_registry.py` を追加した。

## 関連ドキュメント
- `docs/guides/assets/README.md`
- `docs/guides/assets/configuration.md`
- `src/fast_domain/assets/config.py`
- `src/fast_domain/assets/services/asset_delete_service.py`
- `src/fast_domain/assets/services/asset_purge_service.py`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/047_fast_domain_asset_link_registry.md`
