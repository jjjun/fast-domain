# CRUD Endpoint Decorators

このドキュメントでは、mine-pyの`src/api/decorators.py`で提供されるCRUDエンドポイント用デコレータの詳細な使用方法を説明します。

## 概要

これらのデコレータは、FastAPIルート定義における定型的なコードを削減し、データ取得、バリデーション、レスポンス整形などの共通パターンを自動化します。

## デコレータ一覧

- [`list_endpoint`](#list_endpoint) - 一覧取得エンドポイント
- [`read_endpoint`](#read_endpoint) - 単一アイテム取得エンドポイント
- [`create_endpoint`](#create_endpoint) - 作成エンドポイント
- [`update_endpoint`](#update_endpoint) - 更新エンドポイント
- [`delete_endpoint`](#delete_endpoint) - 削除エンドポイント

---

## list_endpoint

リスト取得エンドポイント用デコレータ。ページネーション、フィルタリング、ソート、カウント機能を自動処理します。

### パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス（例: `AniWikiTvGroupRepository`） |
| `query_modifier` | `Callable` | `None` | クエリパラメータを修正する関数 |
| `include_count` | `bool` | `False` | 総件数を含めるか |
| `default_order_by` | `str` | `None` | デフォルトソート順（例: `"created_at:desc"`） |

### 基本的な使用例

```python
@router.get("/ani_wiki/groups", response_model=ListResponse)
@list_endpoint(AniWikiTvGroupRepository)
def read_ani_wiki_groups(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: AniWikiTvGroupFilterParams = Depends(),
):
    pass
```

### デフォルトソート順の指定

```python
@router.get("/voice_scripts", response_model=ListResponse)
@list_endpoint(
    VoiceScriptRepository,
    default_order_by="created_at:desc",
    include_count=True
)
def read_voice_scripts(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: VoiceScriptFilterParams = Depends(),
):
    pass
```

### カスタム後処理（Optional Result Pattern）

エンドポイント関数で `_list_result` パラメータを受け取ることで、結果を加工できます：

```python
@router.get("/ani_wiki/groups/revs", response_model=ListResponse)
@list_endpoint(AniWikiTvGroupRevRepository)
def read_ani_wiki_group_revs(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: AniWikiTvGroupRevFilterParams = Depends(),
    _list_result: dict = None,
):
    '''アニメWikiグループリビジョン一覧取得'''
    if _list_result is None:
        return None

    # 各アイテムに追加処理
    for item in _list_result["items"]:
        item["prev_diff"] = AnimeWikiHtml.parse_diff_html(item.get("prev_diff_content"))

    return _list_result
```

### 結果の構造

```python
{
    "items": [...],      # シリアライズされたアイテムのリスト
    "total": 100,        # include_count=True の場合のみ
    "count": 10          # 現在のページのアイテム数
}
```

---

## read_endpoint

単一アイテム取得エンドポイント用デコレータ。指定されたフィールドでレコードを検索し、404エラーを自動処理します。

### パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `lookup_field` | `str` | `"id"` | 検索に使用するフィールド名 |

### 基本的な使用例

```python
@router.get("/voice_scripts/{script_id}", response_model=ItemResponse)
@read_endpoint(VoiceScriptRepository, lookup_field="id")
def read_voice_script(script_id: int):
    '''ボイススクリプト取得'''
    pass
```

### カスタムルックアップフィールド

```python
@router.get("/ani_wiki/lists/{key}", response_model=ItemResponse)
@read_endpoint(AniWikiTvListRepository, lookup_field="key")
def read_ani_wiki_list(key: str):
    '''アニメWikiリスト取得'''
    pass
```

### カスタム後処理（Optional Result Pattern）

```python
@router.get("/ani_wiki/lists/{key}/content", response_model=ItemResponse)
@read_endpoint(AniWikiTvListRepository, lookup_field="id")
def read_ani_wiki_list_content(
    key: str,
    _item_result: dict = None,
):
    '''アニメWikiリストコンテンツ取得'''
    model = _item_result["_model"]
    res = AnimeWikiHtml.load_content_file(model.content_file_name)
    return {"item": res}
```

### 結果の構造

```python
{
    "item": {...},        # シリアライズされたアイテム
    "_model": <Model>     # 元のSQLAlchemyモデル（後処理用、最終結果からは削除される）
}
```

---

## create_endpoint

作成エンドポイント用デコレータ。データ保存、ユニーク制約違反の処理、カスタムバリデーションを自動化します。

### パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `unique_fields` | `List[str]` | `None` | ユニーク制約フィールド（エラーメッセージ改善用） |
| `pre_save_validator` | `Callable` | `None` | 保存前カスタムバリデーション関数 |

### 基本的な使用例

```python
@router.post("/voice_scripts", response_model=ItemResponse)
@create_endpoint(VoiceScriptRepository)
def create_voice_script(payload: VoiceScriptCreate):
    '''ボイススクリプト作成'''
    pass
```

### ユニークフィールド指定

IntegrityErrorが発生した際、より明確なエラーメッセージを返します：

```python
@router.post("/asset_man/items", response_model=ItemResponse)
@create_endpoint(AssetItemRepository, unique_fields=["title"])
def create_asset_item(model_create: AssetItemCreate):
    '''アセット作成'''
    pass
```

エラーメッセージ例：
- `unique_fields` あり: `"AssetItem with this title already exists"`
- `unique_fields` なし: `"Duplicate assetitem detected"`

### 保存前カスタムバリデーション

```python
def validate_payment_name(payload: FinRecurringPaymentCreate, repo: FinRecurringPaymentRepository):
    existing = repo.get_by_name(payload.name)
    if existing:
        raise HTTPException(status_code=400, detail="Payment with this name already exists")

@router.post("/fin/recurring_payments", response_model=ItemResponse)
@create_endpoint(FinRecurringPaymentRepository, pre_save_validator=validate_payment_name)
def create_fin_recurring_payment(model_create: FinRecurringPaymentCreate):
    '''定期支払い作成'''
    pass
```

### カスタム後処理（Optional Result Pattern）

```python
@router.post("/items/special", response_model=ItemResponse)
@create_endpoint(ItemRepository)
def create_special_item(
    model_create: ItemCreate,
    _created_result: dict = None,
):
    '''特殊処理付きアイテム作成'''
    item = _created_result["_model"]
    item.do_something_special()
    return _created_result
```

### 結果の構造

```python
{
    "item": {...},        # 作成されたアイテム
    "_model": <Model>     # 元のSQLAlchemyモデル（後処理用、最終結果からは削除される）
}
```

---

## update_endpoint

更新エンドポイント用デコレータ。レコード検索、フィールド更新、配列フィールド処理、カスタムバリデーションを自動化します。

### パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `lookup_field` | `str` | `"id"` | 検索に使用するフィールド名 |
| `array_fields` | `Iterable[str]` | `None` | 配列として扱うフィールド（完全置換） |
| `exclude_fields` | `Iterable[str]` | `None` | 更新から除外するフィールド |
| `pre_save_validator` | `Callable` | `None` | 保存前カスタムバリデーション関数 |

### 基本的な使用例

```python
@router.put("/ani_wiki/groups/{key}", response_model=UpdateResponse)
@router.patch("/ani_wiki/groups/{key}", response_model=UpdateResponse)
@update_endpoint(AniWikiTvGroupRepository, lookup_field="key")
def update_ani_wiki_group(
    key: str,
    model_update: AniWikiTvGroupUpdate,
):
    '''アニメWikiグループ更新'''
    pass
```

### 配列フィールドの処理

配列フィールドは、部分更新ではなく完全置換されます：

```python
@router.put("/ani_wiki/lists/{key}", response_model=UpdateResponse)
@update_endpoint(
    AniWikiTvListRepository,
    lookup_field="id",
    array_fields=["studio_names", "broadcaster_names"]
)
def update_ani_wiki_list(
    key: str,
    model_update: AniWikiTvListUpdate,
):
    pass
```

### 保存前カスタムバリデーション

```python
def validate_recurring_payment_name(model, model_update, repo):
    '''名前が変更された場合のユニーク性をチェック'''
    if model_update.name and model_update.name != model.name:
        existing = repo.get_by_name(model_update.name)
        if existing is not None and existing.id != model.id:
            raise HTTPException(
                status_code=400,
                detail="Fin recurring payment with this name already exists"
            )

@router.put("/fin/recurring_payments/{payment_id}", response_model=UpdateResponse)
@router.patch("/fin/recurring_payments/{payment_id}", response_model=UpdateResponse)
@update_endpoint(
    FinRecurringPaymentRepository,
    lookup_field="id",
    array_fields=("tags", "content_patterns"),
    pre_save_validator=validate_recurring_payment_name
)
def update_fin_recurring_payment(payment_id: int, model_update: FinRecurringPaymentUpdate):
    '''recurring_payment を更新する'''
    pass
```

### カスタム後処理（Optional Result Pattern）

```python
@router.put("/ani_wiki/groups/revs/{rev_id}", response_model=UpdateResponse)
@router.patch("/ani_wiki/groups/revs/{rev_id}", response_model=UpdateResponse)
@update_endpoint(AniWikiTvGroupRevRepository, lookup_field="id")
def update_ani_wiki_group_rev(
    rev_id: int,
    model_update: AniWikiTvGroupRevUpdate,
    _updated_result: dict = None,
):
    '''アニメWikiグループリビジョン更新'''
    # prev_diffを追加
    _updated_result["item"]["prev_diff"] = AnimeWikiHtml.parse_diff_html(
        _updated_result["item"].get("prev_diff_content")
    )
    return _updated_result
```

### 結果の構造

```python
{
    "item": {...}         # 更新されたアイテム（_modelは含まれない）
}
```

### 技術的注意事項：Signature Modification

このデコレータは `wrapper.__signature__` を変更して、`_updated_result` パラメータをFastAPIのパラメータ検査から隠します。

**理由:**
1. FastAPIは `inspect.signature()` でエンドポイント関数を解析
2. PUT/PATCHリクエストでは、デフォルト値を持つパラメータがボディフィールドと解釈される
3. Pydanticは先頭アンダースコアのフィールド名を拒否（`NameError`）

**解決策:**
- `wrapper.__signature__` から `_updated_result` を除外
- FastAPIは変更後のシグネチャを参照
- デコレータは実行時に `_updated_result` を kwargs 経由で注入
- エンドポイントは結果を受け取って変更可能

この技術は Python 標準の `inspect.signature()` と `sig.replace()` を使用しており、FastAPIのパラメータ検査メカニズムと互換性があります。

---

## delete_endpoint

削除エンドポイント用デコレータ。レコード検索、削除、成功レスポンス生成を自動化します。

### パラメータ

| パラメータ | 型 | デフォルト | 説明 |
|-----------|-----|-----------|------|
| `repository_class` | `type` | 必須 | リポジトリクラス |
| `lookup_field` | `str` | `"id"` | 検索に使用するフィールド名 |

### 基本的な使用例

```python
@router.delete("/asset_man/items/{item_id}", response_model=DeleteResponse)
@delete_endpoint(AssetItemRepository, lookup_field="id")
def delete_asset_item(item_id: int):
    '''アセット削除'''
    pass
```

### カスタムルックアップフィールド

```python
@router.delete("/ani_wiki/groups/{key}", response_model=DeleteResponse)
@delete_endpoint(AniWikiTvGroupRepository, lookup_field="key")
def delete_ani_wiki_group(key: str):
    '''アニメWikiグループ削除'''
    pass
```

### カスタム後処理（Optional Result Pattern）

削除後のクリーンアップ処理などを実装できます：

```python
@router.delete("/items/{item_id}", response_model=DeleteResponse)
@delete_endpoint(ItemRepository, lookup_field="id")
def delete_item_with_cleanup(
    item_id: int,
    _deleted_result: dict = None,
):
    '''アイテム削除（追加処理付き）'''
    # 削除後の関連データクリーンアップ
    item = _deleted_result["_model"]
    cleanup_related_data(item)
    return _deleted_result
```

### 結果の構造

```python
{
    "item": [{...}],      # 削除されたアイテムのリスト（監査/復元用）
    "_model": <Model>,    # 元のSQLAlchemyモデル（後処理用、最終結果からは削除される）
    "success": True,
    "message": "AssetItem deleted successfully"
}
```

**注意:** `DeleteResponse` は `item` をリスト形式で期待します（監査やアンドゥ機能のため）。

---

## Optional Result Pattern

全てのCRUDデコレータは「Optional Result Pattern」をサポートしています。

### パターンの仕組み

1. **パラメータなし（80%のケース）**: エンドポイント関数で `pass` を使用
   - デコレータが全ての処理を実行
   - 標準的な結果を返す

2. **パラメータあり（20%のケース）**: 結果パラメータ（`_list_result`, `_item_result` など）を受け取る
   - デコレータが結果を注入
   - カスタム処理を実行
   - カスタム結果を返すか、`None` を返してデフォルト結果を使用

### 結果パラメータ名

| デコレータ | パラメータ名 | 型 |
|-----------|-------------|-----|
| `list_endpoint` | `_list_result` | `dict` |
| `read_endpoint` | `_item_result` | `dict` |
| `create_endpoint` | `_created_result` | `dict` |
| `update_endpoint` | `_updated_result` | `dict` |
| `delete_endpoint` | `_deleted_result` | `dict` |

### パラメータの扱い

これらのパラメータは**FastAPIのシグネチャから隠されています**：
- Pydanticバリデーションエラー（先頭アンダースコア）を回避
- デコレータが実行時に注入
- IDEの警告は無視しても安全

### 例：条件付き後処理

```python
@router.get("/items/{item_id}", response_model=ItemResponse)
@read_endpoint(ItemRepository)
def read_item(
    item_id: int,
    include_details: bool = False,  # クエリパラメータ
    _item_result: dict = None,
):
    if not include_details:
        return None  # デフォルト結果を使用
    
    # 詳細情報を追加
    item = _item_result["_model"]
    _item_result["item"]["details"] = fetch_details(item)
    return _item_result
```

---

## 共通機能

### 自動エラーハンドリング

- **404 Not Found**: レコードが見つからない場合（read, update, delete）
- **400 Bad Request**: 
  - ペイロード/ルックアップ値がない
  - IntegrityError（ユニーク制約違反）
  - カスタムバリデーションエラー

### モデル名の取得

全てのデコレータは `repo.model.__name__` を使用してモデル名を取得します：
- 型安全
- リポジトリの命名規則に依存しない
- エラーメッセージが明確

### BaseRepositoryメソッドの活用

- `repo.get_by(column_name, value, single=True)`: レコード検索
- `repo.dict_save(data)`: 辞書からモデル作成・保存
- `repo.save(model)`: モデル保存
- `repo.remove(model)`: モデル削除

---

## ベストプラクティス

### 1. 単純なケースは `pass` を使う

```python
@router.get("/items", response_model=ListResponse)
@list_endpoint(ItemRepository)
def read_items(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(order_by_params),
    filter_params: ItemFilterParams = Depends(),
):
    pass  # デコレータが全て処理
```

### 2. カスタム処理が必要な場合のみ結果パラメータを使う

```python
@router.get("/items/{item_id}", response_model=ItemResponse)
@read_endpoint(ItemRepository)
def read_item(
    item_id: int,
    _item_result: dict = None,
):
    # 特殊な処理
    item = _item_result["_model"]
    _item_result["item"]["computed_field"] = calculate(item)
    return _item_result
```

### 3. pre_save_validatorは複雑な検証のみに使用

単純な検証はPydanticスキーマで行い、複雑な検証（データベースクエリが必要など）のみ `pre_save_validator` を使用します。

### 4. array_fieldsを適切に指定

配列フィールドを更新する場合は、必ず `array_fields` パラメータで指定してください。指定しないと、意図しない部分更新が発生する可能性があります。

### 5. Response Modelを常に指定

```python
@router.get("/items", response_model=ListResponse)  # 必須
@list_endpoint(ItemRepository)
def read_items(...):
    pass
```

これにより、OpenAPI仕様が正確になり、クライアントコード生成が適切に行われます。

---

## トラブルシューティング

### IDE警告: "Parameter '_item_result' has no default value"

**原因:** IDEは関数シグネチャを直接参照  
**解決:** 警告を無視（実行時に安全に注入される）

### エラー: "NameError: Fields must not use names with leading underscores"

**原因:** 結果パラメータをFastAPIが検出  
**解決:** デコレータのバージョンを確認（最新版ではシグネチャから隠されている）

### IntegrityErrorが処理されない

**原因:** `create_endpoint` 以外では自動処理されない  
**解決:** `pre_save_validator` で事前チェック

### カスタム処理が実行されない

**原因:** 結果パラメータ名が間違っている  
**解決:** 正しいパラメータ名を使用（上記の表を参照）

---

## 関連ドキュメント

- [Response Models](./dependencies.md#response-models) - レスポンスモデルの詳細
- [Repositories](../../submod/mine_db/README.md) - BaseRepositoryの使用方法
- [FastAPI Dependencies](./dependencies.md) - 依存関係注入の詳細
