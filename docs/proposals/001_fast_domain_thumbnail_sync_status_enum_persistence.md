# Proposal #001: thumbnail_sync_status enum persistence alignment

## Metadata

| Item | Value |
|------|---|
| ID | 001 |
| Target package | fast-domain |
| Type | bugfix |
| Status | draft |
| Created | 2026-04-18 |
| Updated | 2026-04-18 |

---

## Summary

`AssetItemYoutubeModel.thumbnail_sync_status` の SQLAlchemy enum 定義と、`alembic` migration が投入する実データ表現が一致していません。

現状では migration が `asset_item_youtubes.thumbnail_sync_status` に小文字の `"none"` を保存する一方、モデル定義の `SQLEnum(ThumbnailSyncStatus, ...)` は enum member name である `"NONE"` / `"SYNCED"` / `"FAILED"` / `"MANUAL"` を期待しています。

そのため、既存データに `"none"` が入っている環境で ORM 読み込みが発生すると、次のような例外で失敗します。

```text
LookupError: 'none' is not among the defined enum values.
Enum name: thumbnailsyncstatus. Possible values: NONE, SYNCED, FAILED, MANUAL
```

---

## Background

mine-py 側の `GET /ani/dani/groups` で 2026-04-18 に 500 が発生しました。直接のきっかけは `ani_dani` 側の不要な関連ロードですが、調査の結果、実際に落ちていた根本原因は `fast-domain` 側の `thumbnail_sync_status` enum 永続化不整合でした。

今回の mine-py 側では、`groups` endpoint が不要に `asset_item_youtubes` まで辿らないように修正して回避しています。ただし、`AssetItemYoutubeModel` を読む他の経路では同じ問題が残ります。

---

## Current state

モデル定義では Python enum に小文字 value が定義されています。

```python
class ThumbnailSyncStatus(str, Enum):
    NONE = "none"
    SYNCED = "synced"
    FAILED = "failed"
    MANUAL = "manual"

thumbnail_sync_status: Mapped[ThumbnailSyncStatus] = mapped_column(
    SQLEnum(ThumbnailSyncStatus, name="thumbnailsyncstatus"),
    nullable=False,
    default=ThumbnailSyncStatus.NONE,
)
```

対象: `src/fast_domain/assets/models/asset_item_youtube.py`

一方で migration は文字列カラムとして追加し、server default に `"none"` を設定しています。

```python
op.add_column(
    "asset_item_youtubes",
    sa.Column(
        "thumbnail_sync_status",
        sa.String(20),
        nullable=False,
        server_default="none",
    ),
)
```

対象: `alembic/versions/c7e2a4f8d1b3_add_youtube_thumbnail_storage_fields.py`

この組み合わせだと、SQLAlchemy 側の enum は次を期待します。

```text
['NONE', 'SYNCED', 'FAILED', 'MANUAL']
```

一方、DB 側には次が入り得ます。

```text
none
synced
failed
manual
```

つまり、read path で不整合が発生します。

---

## Reproduction

以下の観察で不整合を確認できます。

1. モデル定義から SQLAlchemy enum を確認すると `col.enums == ['NONE', 'SYNCED', 'FAILED', 'MANUAL']` になる。
2. migration は `server_default="none"` を設定している。
3. DB に `"none"` が入った行を ORM で読むと `LookupError` が発生する。

再現イメージ:

```python
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel

col = AssetItemYoutubeModel.__table__.c.thumbnail_sync_status.type
print(col.enums)
# ['NONE', 'SYNCED', 'FAILED', 'MANUAL']
```

既存DBまたは raw insert:

```sql
INSERT INTO asset_item_youtubes (..., thumbnail_sync_status)
VALUES (..., 'none');
```

その後に ORM 読み込み:

```python
session.get(AssetItemYoutubeModel, some_id)
```

結果:

```text
LookupError: 'none' is not among the defined enum values
```

---

## Proposed fix

永続化表現を enum member name ではなく enum value に統一するのが安全です。

具体案:

```python
thumbnail_sync_status: Mapped[ThumbnailSyncStatus] = mapped_column(
    SQLEnum(
        ThumbnailSyncStatus,
        name="thumbnailsyncstatus",
        values_callable=lambda enum_cls: [member.value for member in enum_cls],
    ),
    nullable=False,
    default=ThumbnailSyncStatus.NONE,
)
```

これにより ORM が期待する値は `"none"` / `"synced"` / `"failed"` / `"manual"` となり、既存 migration と整合します。

---

## Migration strategy

今回のケースでは migration 側がすでに小文字値を保存しているため、コード修正だけで直る可能性が高いです。

ただし次の確認は必要です。

1. 既存環境に `"NONE"` のような大文字データが混在していないか。
2. PostgreSQL native enum を後続 migration で導入していないか。
3. テストや fixture が大文字名を前提にしていないか。

もし大文字データが混在するなら、読み込み前に小文字値へ寄せるデータ migration が必要です。

---

## Test expectations

最低限ほしいテストは次です。

1. `thumbnail_sync_status="none"` を持つ `asset_item_youtubes` 行を ORM で正常に読めること。
2. 新規作成時に `ThumbnailSyncStatus.NONE` を保存すると DB 上で `"none"` になること。
3. `SYNCED` / `FAILED` / `MANUAL` も同様に小文字値で round-trip すること。

---

## Impact

影響範囲は `AssetItemYoutubeModel` を読むすべての経路です。

例:

- asset API
- youtube asset repository
- 他ドメインからの関連ロード
- バックグラウンド同期処理

mine-py では `ani_dani/groups` の関連ロード経由で顕在化しましたが、根本的には fast-domain の asset model 全体に関わる不具合です。

---

## References

- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/assets/models/asset_item_youtube.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/alembic/versions/c7e2a4f8d1b3_add_youtube_thumbnail_storage_fields.py`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/ani_dani/models/ani_dani_group.py`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/tests/domains/ani_dani/api/test_dani_routes.py`

---

## Conclusion

`thumbnail_sync_status` は migration では value ベース、ORM では name ベースになっており、現在は保存表現が二重化しています。

fast-domain 側で enum 永続化ルールを value ベースへ明示的に固定し、round-trip テストを追加するのが妥当です。
