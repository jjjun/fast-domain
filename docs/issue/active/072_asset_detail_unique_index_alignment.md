# Issue 072: asset detail テーブルの unique 制約 / index 定義の整合

## 概要

`asset_item_links` と `asset_item_youtubes` の `asset_item_id` カラムに
`unique=True, index=True` が同時に指定されている。
この組み合わせにより、init migration が **UniqueConstraint** と **通常の index** を二重に作成し、
consumer プロジェクト（mine-py）で `alembic check` が常に差分を検出する問題が発生している。

## 現状の問題点

### 1. モデル定義の冗長な指定

```python
# asset_item_link.py / asset_item_youtube.py
asset_item_id: Mapped[int] = mapped_column(
    sa.ForeignKey("asset_items.id", ondelete="CASCADE"),
    unique=True,
    index=True,   # ← unique=True があれば不要
)
```

- `unique=True` → SQLAlchemy が **UniqueConstraint** を生成 → PostgreSQL が暗黙の **unique index** を作成
- `index=True` → Alembic が追加で **通常の index** (`ix_asset_item_links_asset_item_id`) を生成
- 結果として同一カラムに unique index + 通常 index の 2 つが存在する

### 2. init migration の二重定義

`da567bc9c62c_init.py` の upgrade で:

```python
# UniqueConstraint → PostgreSQL が暗黙の unique index を作成
sa.UniqueConstraint("asset_item_id"),

# さらに通常の index を明示作成
op.create_index("ix_asset_item_links_asset_item_id", "asset_item_links", ["asset_item_id"])
```

### 3. alembic check の恒常的な差分検出

Alembic autogenerate は `unique=True, index=True` を見て
「`ix_*` という名前の **unique** index が必要」と判断するが、
実際の DB には「constraint 由来の unique index（名前が異なる）+ 通常の index `ix_*`」が存在する。

この不一致により `alembic check` が毎回差分を報告し、CI が通らない。

### 4. 影響範囲

| テーブル | `unique=True` | `index=True` | 影響 |
|---|---|---|---|
| `asset_item_links` | ✅ | ✅（冗長） | 二重 index |
| `asset_item_youtubes` | ✅ | ✅（冗長） | 二重 index |
| `asset_item_audios` | ❌ | ✅ | 問題なし |
| `asset_item_videos` | ❌ | ✅ | 問題なし |

## 設計方針: 案B — モデルを DB 実態に合わせる

### 方針

- `unique=True` がある場合、PostgreSQL は暗黙の unique index を作成するため `index=True` は不要
- モデルから `index=True` を削除し、init migration からも冗長な `create_index` を除去する
- consumer 側では既存の通常 index をドロップするマイグレーションを作成する

### fast-domain 側の変更

#### 1. モデル修正

`asset_item_link.py` / `asset_item_youtube.py`:

```python
asset_item_id: Mapped[int] = mapped_column(
    sa.ForeignKey("asset_items.id", ondelete="CASCADE"),
    unique=True,
    # index=True を削除
)
```

#### 2. init migration 修正

`da567bc9c62c_init.py` から以下を除去:

- upgrade: `op.create_index("ix_asset_item_links_asset_item_id", ...)`
- upgrade: `op.create_index("ix_asset_item_youtubes_asset_item_id", ...)`
- downgrade: 対応する `op.drop_index(...)` 

### consumer (mine-py) 側の変更

既存 DB から冗長な通常 index をドロップするマイグレーションを作成:

```python
def upgrade():
    op.drop_index("ix_asset_item_links_asset_item_id", table_name="asset_item_links")
    op.drop_index("ix_asset_item_youtubes_asset_item_id", table_name="asset_item_youtubes")

def downgrade():
    op.create_index("ix_asset_item_links_asset_item_id", "asset_item_links", ["asset_item_id"])
    op.create_index("ix_asset_item_youtubes_asset_item_id", "asset_item_youtubes", ["asset_item_id"])
```

## 検証方法

1. fast-domain のモデル + init migration を修正
2. mine-py でドロップマイグレーションを作成・適用
3. `alembic check` で差分が 0 になることを確認
4. テスト全件パス確認

## 備考

- `asset_item_audios` / `asset_item_videos` は `unique=True` がなく `index=True` のみなので変更不要
- audio / video は 1 つの asset_item に複数紐付く可能性があるモデル設計

---

**作成日:** 2026-04-18
