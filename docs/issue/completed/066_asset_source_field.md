# Issue #066: AssetItemModel に source フィールドを追加する

## ステータス

- **作成日**: 2026-04-17
- **完了日**: 2026-04-17
- **優先度**: 中
- **複雑度**: 低

---

## 問題説明

mine-py では複数のドメイン（`ani_dani`, `ani_niconico`, `ani_yt`, `voicescript` など）が
`SyncAssetIngestionService` を通じて大量のアセットを登録している。  
現状、登録経路を記録するフィールドがなく、「どのドメインが作成したアセットか」を
フィルタする手段がない。

---

## 期待される動作

- `AssetItemModel` に `source: str` カラムが追加される（`nullable=False`, `default=""`）
- `SyncAssetIngestionService` の各メソッドが `source` パラメータを受け取れる
- 新規アセット作成時に `source` が保存される
- 既存アセットの再利用時（同一 identity の create-or-link）は `source` を上書きしない
- `AssetCreateService.create_file_backed_asset` も `source` パラメータを受け取れる
- `AssetItemRepository._build_filters`（async）に `source` フィルタが追加される
- レスポンス（`AssetItemBaseResponse`）に `source` フィールドが含まれる
- Alembic マイグレーションが追加される

---

## source 値の規約（決定済み）

| 登録経路 | `source` 値 |
|---------|------------|
| 管理 API / 管理画面（`AssetCreateService` 経由） | `"admin"` 固定 |
| mine-py 各ドメインのタスク/サービス | `"ani_dani"`, `"ani_niconico"` 等（呼び出し元が指定） |
| Invoke / CLI タスク（各ドメイン実装） | 各ドメインがドメイン名を固定で渡す |
| マイグレーション後の既存データ | `""` ＝「不明・レガシー」として扱う |

**`source = ""` の意味**: 「未設定 / 不明」。意図を持った登録経路ではない。  

**空文字防止ガード方針:**  
`SyncAssetIngestionService` や `AssetCreateService` への呼び出しで
`source=""` のまま呼ぶことは許可するが（既存互換・マイグレーション後データの扱い）、
**管理 API ルートだけは呼び出し側で `source="admin"` を必ず渡す**。  
将来的に `source=""` の件数をモニタリングし、想定外の空文字登録が減らない場合は
サービス層でのバリデーションを追加することを検討する（今回はスコープ外）。

---

## 実装計画

### 1. モデル: `AssetItemModel` に `source` カラムを追加

**ファイル**: `src/fast_domain/assets/models/asset_item.py`

`visibility` カラムの直後に追加する：

```python
source: Mapped[str] = mapped_column(
    String(128),
    nullable=False,
    default="",
    info={"description": "Registration origin (e.g. domain name or process name)"},
)
```

### 2. 同期 Ingestion: `SyncAssetIngestionService` に `source` を追加

**ファイル**: `src/fast_domain/assets/services/sync_asset_ingestion_service.py`

- `create_or_link_image_from_bytes` に `source: str = ""` を追加し、`_persist_new_image_asset` へ渡す
- `create_or_link_image_from_url` に `source: str = ""` を追加し、`create_or_link_image_from_bytes` 呼び出しへ渡す
- `_persist_new_image_asset` のシグネチャに `source: str = ""` を追加し、`AssetItemModel(...)` コンストラクタに渡す

既存アセットが見つかった場合（`_get_existing_asset_by_identity` が non-None を返す）は
そのまま返すため、自動的に `source` は上書きされない。

### 3. 非同期 Create: `AssetCreateService.create_file_backed_asset` に `source` を追加

**ファイル**: `src/fast_domain/assets/services/asset_create_service.py`

- `create_file_backed_asset` のシグネチャに `source: str = ""` を追加
- `AssetItemModel(...)` コンストラクタに `source=source` を追加

管理 API のルート（`POST /assets/...`）からの呼び出しでは、
**呼び出し側で `source="admin"` を固定で渡す**。  
フォームやリクエストスキーマに `source` フィールドは追加しない（クライアントが任意値を書けないようにするため）。

### 4. リポジトリ: `AssetItemFilterParams` と `_build_filters` に `source` を追加

**ファイル**: `src/fast_domain/assets/repositories/asset_item.py`

```python
class AssetItemFilterParams(FilterParams):
    q: Optional[str] = None
    type: Optional[AssetType] = None
    source: Optional[str] = None   # ← 追加
```

`AssetItemRepository._build_filters` に追加：

```python
if params.source is not None:
    filters.append(self.model.source == params.source)
```

`SyncAssetItemRepository` は現在 `_build_filters` を持たないが、
将来のリスト API 向けに同様のフィルタパターンを用意することを検討する（today はスコープ外）。

### 5. レスポンスに `source` を追加

**ファイル**: `src/fast_domain/assets/schemas/asset_item.py`

`AssetItemBaseResponse` に追加：

```python
source: str
```

`serializers.py` が `AssetItemModel` から直接フィールドを読んでいる場合は動作確認のみ。

### 6. Alembic マイグレーション

```
poetry run alembic revision --autogenerate -m "add source to asset_items"
```

生成されたマイグレーションを確認し、`source VARCHAR(128) NOT NULL DEFAULT ''` の追加が
正しく含まれていることを確認する。

---

## 完了基準

- [x] `AssetItemModel.source` カラムが追加されている
- [x] `SyncAssetIngestionService.create_or_link_image_from_url` が `source` を受け取れる
- [x] `SyncAssetIngestionService.create_or_link_image_from_bytes` が `source` を受け取れる
- [x] 新規作成時に `source` が DB に保存される
- [x] 既存アセット（同一 identity）返却時に `source` は上書きされない
- [x] `AssetCreateService.create_file_backed_asset` が `source` を受け取れる
- [x] `AssetItemFilterParams.source` フィルタが動作する
- [x] `AssetItemBaseResponse.source` がレスポンスに含まれる
- [x] Alembic マイグレーションが追加されている
- [x] 既存テストが通過する
- [x] `source` の動作を確認する最小テストが追加されている

---

## 関連ドキュメント

- [Proposal: Asset Source Field](../../../../mine-py/docs/proposals/fast_domain_asset_source_field.md)  
  ※ mine-py 側の参考資料
- `src/fast_domain/assets/models/asset_item.py`
- `src/fast_domain/assets/services/sync_asset_ingestion_service.py`
- `src/fast_domain/assets/services/asset_create_service.py`
- `src/fast_domain/assets/repositories/asset_item.py`
- `src/fast_domain/assets/schemas/asset_item.py`
- `docs/guides/assets/README.md`
- `docs/guides/testing/assets_testing.md`
