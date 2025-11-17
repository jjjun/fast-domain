# Validator Mixin パターン

## 概要

Pydanticの`@field_validator`デコレータを使用したバリデーションロジックを、Create/Updateスキーマ間で共有するためのパターンです。

## 問題

従来の実装では、CreateスキーマとUpdateスキーマで同じバリデーションロジックを重複して記述していました。

```python
class FinRecurringPaymentCreate(BaseModel):
    name: str
    
    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name cannot be empty")
        return value

class FinRecurringPaymentUpdate(BaseModel):
    name: Optional[str] = None
    
    @field_validator("name")
    @classmethod
    def validate_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        value = value.strip()  # 重複！
        if not value:
            raise ValueError("name cannot be empty")  # 重複！
        return value
```

## 解決方法: Validator Mixin

バリデーションロジックを Mixin クラスに抽出し、多重継承で共有します。

### 1. Validator Mixin の作成

```python
# src/models/validators/fin_recurring_payment.py
from typing import Optional
from pydantic import field_validator

class FinRecurringPaymentValidatorMixin:
    """FinRecurringPayment用バリデーションロジック"""

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value  # Update用にNoneを許可
        value = value.strip()
        if not value:
            raise ValueError("name cannot be empty")
        return value
```

### 2. スキーマでの使用

```python
# src/api/schemas/fin_recurring_payment.py
from pydantic import BaseModel
from src.models.validators.fin_recurring_payment import FinRecurringPaymentValidatorMixin

class FinRecurringPaymentCreate(BaseModel, FinRecurringPaymentValidatorMixin):
    name: str
    price: str
    # バリデーターは自動的に継承される

class FinRecurringPaymentUpdate(BaseModel, FinRecurringPaymentValidatorMixin):
    name: Optional[str] = None
    price: Optional[str] = None
    # 同じバリデーターが適用される（None値は自動でスキップ）
```

## メリット

1. **DRY原則**: バリデーションロジックを1箇所で管理
2. **保守性**: ロジック変更時に1箇所の修正で済む
3. **一貫性**: Create/Update間でバリデーションの挙動が統一
4. **型安全**: Pydanticの型チェックが機能
5. **継承可能**: `@field_validator`がMixinから正しく継承される

## ディレクトリ構造

```
src/
├── models/
│   ├── validators/
│   │   ├── __init__.py
│   │   ├── fin_recurring_payment.py
│   │   ├── asset_item.py
│   │   └── voice_script.py
│   └── fin_recurring_payment.py
└── api/
    └── schemas/
        └── fin_recurring_payment.py
```

## 実装ガイドライン

### バリデーターの命名規則

```python
class ModelNameValidatorMixin:
    """ModelName用バリデーションロジック"""
    
    @field_validator("field_name")
    @classmethod
    def validate_field_name(cls, value: Optional[T]) -> Optional[T]:
        """field_name フィールドのバリデーション
        
        - None の場合はそのまま返す（Update用）
        - 実際のバリデーションロジック
        """
        if value is None:
            return value
        # バリデーション処理
        return value
```

### None値の取り扱い

**重要**: バリデーターは必ず`Optional`型を受け入れ、Noneの場合はそのまま返す必要があります。

```python
@field_validator("name")
@classmethod
def validate_name(cls, value: Optional[str]) -> Optional[str]:
    if value is None:
        return value  # Update時にフィールドを更新しない場合
    # 以下、実際のバリデーション
```

これにより:
- **Create**: `name: str`（必須） → バリデーション実行
- **Update**: `name: Optional[str] = None`（任意） → None時はスキップ、値がある時はバリデーション実行

## 複数フィールドのバリデーション

複数のフィールドに対するバリデーターも定義可能:

```python
class ModelValidatorMixin:
    @field_validator("field1", "field2", "field3")
    @classmethod
    def validate_multiple_fields(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        # 共通のバリデーションロジック
        return value.strip()
```

## モデル横断的なバリデーション

Pydanticの`model_validator`を使用した複雑なバリデーションも可能:

```python
from pydantic import model_validator

class ModelValidatorMixin:
    @model_validator(mode='after')
    def validate_model(self):
        """複数フィールド間の整合性チェック"""
        if self.start_date and self.end_date:
            if self.start_date > self.end_date:
                raise ValueError("start_date must be before end_date")
        return self
```

## テスト例

```python
def test_validator_mixin_inheritance():
    """Mixinから正しく継承されることを確認"""
    # Create: 必須フィールド
    create = ModelCreate(name="  Test  ")
    assert create.name == "Test"
    
    # Update: Optional、Noneを許可
    update = ModelUpdate(name=None)
    assert update.name is None
    
    # Update: 値がある場合はバリデーション
    update = ModelUpdate(name="  Test  ")
    assert update.name == "Test"
    
    # 両方で空文字列はエラー
    with pytest.raises(ValueError):
        ModelCreate(name="")
    with pytest.raises(ValueError):
        ModelUpdate(name="")
```

## 参考

- [Pydantic Validators Documentation](https://docs.pydantic.dev/latest/concepts/validators/)
- [Python Multiple Inheritance (MRO)](https://docs.python.org/3/tutorial/classes.html#multiple-inheritance)
