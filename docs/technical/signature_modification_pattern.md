# Signature Modification Pattern for FastAPI Decorators

## 概要

FastAPI のエンドポイント関数をラップするデコレータで、「隠しパラメータ」を注入する際に `__signature__` を修正するパターンについて説明します。

## 背景

### 問題の発生

FastAPI で PUT/PATCH エンドポイントのデコレータを実装する際、以下のような問題が発生しました：

```python
@update_endpoint(SomeRepository)
def update_item(
    item_id: int,
    model_update: ItemUpdate,
    _updated_result: dict = None,  # デコレータが注入するパラメータ
):
    # _updated_result を使って後処理
    _updated_result["item"]["extra"] = "some value"
    return _updated_result
```

**エラー:**
```
NameError: Fields must not use names with leading underscores; 
e.g., use 'updated_result' instead of '_updated_result'.
```

### 原因

1. **FastAPI のパラメータ検出**: FastAPI は `inspect.signature()` を使ってエンドポイント関数のパラメータを解析
2. **PUT/PATCH のボディ解釈**: PUT/PATCH リクエストでは、デフォルト値を持つパラメータをリクエストボディのフィールドと解釈
3. **Pydantic の制約**: Pydantic は先頭にアンダースコアを持つフィールド名を拒否

### GET リクエストでは問題なし

GET リクエスト（`@list_endpoint` デコレータ）では同じパターンが動作します：

```python
@list_endpoint(SomeRepository)
def read_items(
    pagination: dict = Depends(pagination_params),
    _list_result: dict = None,  # これは問題なく動作
):
    pass
```

**理由**: GET リクエストにはボディがないため、パラメータはクエリパラメータとして解釈され、Pydantic のバリデーションを通らない。

## 解決策：Signature Modification

### 実装方法

```python
import inspect
from functools import wraps

def update_endpoint(repository_class: type):
    def decorator(func: Callable):
        # 元の関数のシグネチャを取得
        sig = inspect.signature(func)
        
        # _updated_result パラメータを除外した新しいパラメータリストを作成
        new_params = [
            param for name, param in sig.parameters.items()
            if name != '_updated_result'
        ]
        
        @wraps(func)
        def wrapper(*args, **kwargs):
            # ... デコレータの処理（データ取得・更新など）...
            result = {"item": model.to_dict()}
            
            # 元の関数が _updated_result を受け取る場合は注入
            if '_updated_result' in sig.parameters:
                kwargs['_updated_result'] = result
                custom_result = func(*args, **kwargs)
                return custom_result if custom_result is not None else result
            else:
                return result
        
        # ★重要: wrapperのシグネチャを変更して_updated_resultを隠す
        wrapper.__signature__ = sig.replace(parameters=new_params)
        
        return wrapper
    return decorator
```

### 仕組み

1. **オリジナルのシグネチャを保存**: `sig = inspect.signature(func)`
2. **新しいシグネチャを作成**: `_updated_result` を除外したパラメータリストを作成
3. **シグネチャを上書き**: `wrapper.__signature__ = sig.replace(parameters=new_params)`
4. **実行時に注入**: デコレータ内で `kwargs['_updated_result'] = result` として注入

### FastAPI の視点

- **FastAPI が見るもの**: 修正後のシグネチャ（`_updated_result` なし）
- **実行時に起こること**: デコレータが `_updated_result` を kwargs に追加して関数を呼び出す

## コード量の比較

### 現在のデコレータパターン（推奨）

```python
@router.put("/items/{item_id}", response_model=UpdateResponse)
@update_endpoint(ItemRepository)
def update_item(
    item_id: int,
    model_update: ItemUpdate,
    _updated_result: dict = None,
):
    _updated_result["item"]["extra"] = process(...)
    return _updated_result
```

**コード行数: 約12行**

### FastAPI 標準アプローチ（Dependency Injection）

```python
def get_item(item_id: int) -> Item:
    repo = ItemRepository()
    item = repo.get_by("id", item_id, single=True)
    if not item:
        raise HTTPException(status_code=404, detail="Not found")
    return item

@router.put("/items/{item_id}", response_model=UpdateResponse)
def update_item(
    item_id: int,
    model_update: ItemUpdate,
    item: Item = Depends(get_item),
    repo: ItemRepository = Depends(lambda: ItemRepository()),
):
    update_model_fields(item, model_update)
    repo.save(item)
    result = {"item": item.to_dict()}
    result["item"]["extra"] = process(...)
    return result
```

**コード行数: 約25行（依存関数含む）**

### シンプルな関数呼び出し

```python
@router.put("/items/{item_id}", response_model=UpdateResponse)
def update_item(
    item_id: int,
    model_update: ItemUpdate,
):
    repo = ItemRepository()
    item = repo.get_by("id", item_id, single=True)
    if not item:
        raise HTTPException(status_code=404, detail="Not found")
    
    update_model_fields(item, model_update)
    repo.save(item)
    
    result = {"item": item.to_dict()}
    result["item"]["extra"] = process(...)
    return result
```

**コード行数: 約15行**

## 技術的詳細

### Python の `__signature__` 属性

Python 3.3+ では、関数オブジェクトに `__signature__` 属性を設定することで、`inspect.signature()` の返す結果をオーバーライドできます。

```python
>>> def original(a, b, _hidden=None):
...     pass
>>> sig = inspect.signature(original)
>>> print(sig)
(a, b, _hidden=None)

>>> new_params = [p for n, p in sig.parameters.items() if n != '_hidden']
>>> original.__signature__ = sig.replace(parameters=new_params)
>>> print(inspect.signature(original))
(a, b)
```

### FastAPI の Parameter Inspection

FastAPI は以下の流れでパラメータを解析します：

1. `inspect.signature(endpoint_func)` でシグネチャを取得
2. 各パラメータの型・デフォルト値を確認
3. **GET**: デフォルト値のあるパラメータ → クエリパラメータ
4. **PUT/PATCH**: デフォルト値のあるパラメータ → ボディフィールドの可能性
5. Pydantic でボディモデルを構築 → アンダースコアで始まる名前を拒否

### 互換性と安定性

- ✅ **Python 標準機能**: `inspect.signature()` と `sig.replace()` は Python 3.3+ の標準機能
- ✅ **FastAPI 互換**: FastAPI は `inspect.signature()` に依存しているため、この手法は互換性が高い
- ✅ **将来性**: Python の `inspect` モジュールは安定した API で、破壊的変更は稀
- ⚠️ **非公式パターン**: FastAPI 公式ドキュメントには記載されていない手法

## 使用例

### 基本的な使用

```python
@router.put("/items/{item_id}", response_model=UpdateResponse)
@update_endpoint(ItemRepository)
def update_item(
    item_id: int,
    model_update: ItemUpdate,
):
    pass  # デコレータが自動処理
```

### 後処理あり

```python
@router.put("/items/{item_id}", response_model=UpdateResponse)
@update_endpoint(ItemRepository)
def update_item(
    item_id: int,
    model_update: ItemUpdate,
    _updated_result: dict = None,
):
    # 追加の後処理
    _updated_result["item"]["processed_at"] = datetime.now()
    return _updated_result
```

### 配列フィールドの処理

```python
@router.put("/items/{item_id}", response_model=UpdateResponse)
@update_endpoint(
    ItemRepository,
    array_fields=["tags", "categories"]
)
def update_item(
    item_id: int,
    model_update: ItemUpdate,
):
    pass
```

## まとめ

### メリット

- ✅ **コード量削減**: 標準的な方法の半分以下のコード量
- ✅ **DRY原則**: ボイラープレートを完全排除
- ✅ **一貫性**: すべてのエンドポイントで同じパターン
- ✅ **拡張性**: オプションパラメータで柔軟にカスタマイズ可能

### 注意点

- ⚠️ **非公式パターン**: FastAPI の公式推奨ではない
- ⚠️ **ドキュメント化**: チームメンバーへの説明が必要
- ⚠️ **IDE サポート**: 一部の IDE では型ヒントが正しく認識されない可能性

### 推奨事項

- ✅ このパターンを使用する場合は、コードコメントで理由を明記
- ✅ プロジェクトドキュメントで説明
- ✅ 新しいメンバーに対してオンボーディング時に説明

## 参考資料

- [Python inspect module](https://docs.python.org/3/library/inspect.html)
- [FastAPI Dependencies](https://fastapi.tiangolo.com/tutorial/dependencies/)
- [Pydantic Field Names](https://docs.pydantic.dev/latest/concepts/models/#field-names)

## 変更履歴

- 2025-11-08: 初版作成
