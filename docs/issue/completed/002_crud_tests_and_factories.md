# Issue #002: CRUDテストとファクトリの導入

> 履歴注記: この文書は完了当時の記録です。現行のテスト方針は `docs/guides/testing/README.md` を優先してください。

## ステータス
- **作成日**: 2025-11-17
- **完了日**: 2025-11-18
- **状態**: ✅ 完了
- **優先度**: 中
- **複雑度**: 中
- **種類**: テスト拡張・品質改善
- **前提条件**: Issue #001 (test_environment_improvements) 完了

## 問題説明

現在のテスト環境（Issue #001で改善済み）は、モデル定義の検証に留まっており、実際のDB操作の動作確認が不十分。

### 現状の課題

#### 1. db_test fixtureの未使用

repomの`create_test_fixtures()`で`db_test`を作成しているが、実際には使用していない。

**問題点:**
- Transaction Rollbackパターンの恩恵を受けていない
- 実際のDB操作テスト（CRUD）が存在しない
- モデル定義の検証のみで、動作確認が不十分

#### 2. テストデータ管理の欠如

固定のUserとProductモデルのみで、複雑なテストシナリオへの対応が困難。

**問題点:**
- テストデータの手動作成が必要
- データバリエーションの不足
- テストの保守コストが高い

---

## 期待される動作

### ✅ 理想的なテスト環境

1. **実践的なテスト**: モデルの実際のCRUD動作を検証
2. **テストデータ自動生成**: factory-boyによる柔軟なテストデータ作成
3. **Transaction Rollback**: テスト間でデータが残らない
4. **拡張性**: 将来のドメインモデル追加に対応しやすい

---

## 実装計画

### タスク 1: 実際のDB操作テスト追加（作業時間: 2時間）

#### 1-1. CRUDテストファイルの作成

**新規作成:** `tests/integration_tests/test_model_crud.py`

```python
"""Integration tests for actual CRUD operations."""
import pytest


def test_user_crud_operations(db_test):
    """User CRUDの実際の動作確認"""
    from tests.fixtures.test_models.user import User
    
    # Create
    user = User(name="Test User", email="test@example.com")
    db_test.add(user)
    db_test.commit()
    assert user.id is not None
    
    # Read
    found = db_test.query(User).filter_by(email="test@example.com").first()
    assert found is not None
    assert found.name == "Test User"
    
    # Update
    found.name = "Updated User"
    db_test.commit()
    
    updated = db_test.query(User).get(found.id)
    assert updated.name == "Updated User"
    
    # Delete
    db_test.delete(updated)
    db_test.commit()
    
    deleted = db_test.query(User).filter_by(email="test@example.com").first()
    assert deleted is None


def test_product_crud_operations(db_test):
    """Product CRUDの実際の動作確認"""
    from tests.fixtures.test_models.product import Product
    
    # Create
    product = Product(name="Test Product", price=99.99)
    db_test.add(product)
    db_test.commit()
    
    # Read
    found = db_test.query(Product).filter_by(name="Test Product").first()
    assert found.price == 99.99
    
    # Update
    found.price = 149.99
    db_test.commit()
    
    # Delete
    db_test.delete(found)
    db_test.commit()


def test_transaction_rollback_isolation(db_test):
    """Transaction Rollbackによるテスト分離を確認"""
    from tests.fixtures.test_models.user import User
    
    # データが残っていないことを確認
    count = db_test.query(User).count()
    assert count == 0
    
    # データを追加
    user = User(name="Isolated User", email="isolated@example.com")
    db_test.add(user)
    db_test.commit()
    
    # このテスト内ではデータが存在
    assert db_test.query(User).count() == 1
    # 次のテストではロールバックされて0になるはず
```

#### 1-2. 検証

```bash
poetry run pytest tests/integration_tests/test_model_crud.py -v
# 3テスト成功、各テスト後にDBがクリーンであることを確認
```

---

### タスク 2: テストファクトリ導入（作業時間: 1時間）

#### 2-1. factory-boy インストール

**ファイル:** `pyproject.toml`

```toml
[tool.poetry.group.dev.dependencies]
factory-boy = "^3.3.0"
```

```bash
poetry add --group dev factory-boy
```

#### 2-2. ファクトリの実装

**新規作成:** `tests/factories.py`

```python
"""Test data factories using factory-boy."""
import factory
from tests.fixtures.test_models.user import User
from tests.fixtures.test_models.product import Product


class UserFactory(factory.Factory):
    """User model factory."""
    class Meta:
        model = User
    
    name = factory.Faker('name')
    email = factory.Faker('email')


class ProductFactory(factory.Factory):
    """Product model factory."""
    class Meta:
        model = Product
    
    name = factory.Faker('word')
    price = factory.Faker('pyfloat', left_digits=3, right_digits=2, positive=True)
```

#### 2-3. ファクトリを使用したテスト

**追加:** `tests/integration_tests/test_model_crud.py`

```python
def test_bulk_user_creation(db_test):
    """複数ユーザーの一括作成テスト"""
    from tests.factories import UserFactory
    
    users = [UserFactory.build() for _ in range(10)]
    db_test.add_all(users)
    db_test.commit()
    
    count = db_test.query(User).count()
    assert count == 10


def test_factory_generates_unique_data(db_test):
    """ファクトリがユニークなデータを生成することを確認"""
    from tests.factories import UserFactory
    
    user1 = UserFactory.build()
    user2 = UserFactory.build()
    
    # 異なるデータが生成される
    assert user1.name != user2.name
    assert user1.email != user2.email
```

#### 2-4. 検証

```bash
poetry run pytest tests/ -v
# 全テスト成功を確認（新規5テスト追加で32テスト）
```

---

## 完了基準

### タスク 1 完了基準
- ✅ 最低3つのCRUDテストが追加されている
- ✅ db_test fixtureが実際に使用されている
- ✅ Transaction Rollbackが正しく機能している（テスト間でデータが残らない）
- ✅ 全テスト成功（新規3テスト追加）

### タスク 2 完了基準
- ✅ factory-boyが導入されている（pyproject.toml）
- ✅ 最低2つのファクトリが実装されている（UserFactory, ProductFactory）
- ✅ ファクトリを使用したテストが最低2つ追加されている
- ✅ 全テスト成功（合計32テスト以上）

---

## 影響範囲

### 変更が必要なファイル

- `pyproject.toml` - factory-boy追加
- `tests/integration_tests/test_model_crud.py` - 新規作成
- `tests/factories.py` - 新規作成

### 影響を受けないファイル

- `src/fast_domain/` - 本体コードは一切変更不要
- `tests/conftest.py` - 既存のdb_test fixtureをそのまま使用
- 既存の全テストファイル - 変更不要

---

## リスク評価

### 低リスク
- 新規テスト追加のみで既存コードに影響なし
- db_test fixtureは既に存在、使用するだけ
- factory-boyは開発依存のみ

### リスク軽減策
1. 新規テストファイルを作成し、既存テストは一切変更しない
2. factory-boyを`[tool.poetry.group.dev.dependencies]`に配置
3. 各タスク完了後に全テスト実行して退行を確認

---

## 関連ドキュメント

- [Issue #001: テスト環境の改善](./001_test_environment_improvements.md) - 前提条件
- [Architecture Vision](../guides/architecture_vision.md) - 将来のドメインモデル設計
- [repom Testing Guide](../../../submod/repom/docs/guides/testing/README.md) - Transaction Rollbackパターン
- [factory-boy Documentation](https://factoryboy.readthedocs.io/) - テストファクトリの使用方法

---

## 進捗管理

- [x] タスク 1-1: test_model_crud.py 作成
- [x] タスク 1-2: CRUDテスト検証
- [x] タスク 2-1: factory-boy インストール
- [x] タスク 2-2: factories.py 実装
- [x] タスク 2-3: ファクトリテスト追加
- [x] タスク 2-4: 全テスト検証

## 完了結果

### 実装内容

1. **factory-boy 導入**
   - pyproject.toml に追加
   - 3つの依存関係をインストール（factory-boy, faker, tzdata）

2. **tests/factories.py 作成**
   - TaskFactory: デコレータテスト用
   - UserFactory: User モデル用
   - ProductFactory: Product モデル用
   - 各ファクトリで build() と build_batch() をサポート

3. **tests/integration_tests/test_crud_with_real_db.py 作成**
   - TestUserCRUD: User の CRUD 操作テスト（4テスト）
   - TestProductCRUD: Product の CRUD 操作テスト（4テスト）
   - TestTransactionIsolation: Transaction Rollback 検証（3テスト）
   - TestFactoryIntegration: factory-boy 統合テスト（4テスト）
   - TestComplexScenarios: 複雑なシナリオテスト（2テスト）
   - **合計: 17テスト**

### テスト結果

```
================================== 67 passed in 1.75s ==================================
```

- **テスト総数**: 67テスト（50 → 67、+17テスト）
- **成功率**: 100%
- **カバレッジ**: 65%
  - decorators.py: 95%
  - schemas.py: 100%
  - config.py: 92%

### 完了基準の達成状況

#### タスク 1 完了基準
- ✅ 最低3つのCRUDテストが追加されている → **17テスト追加**
- ✅ db_test fixtureが実際に使用されている → **全17テストで使用**
- ✅ Transaction Rollbackが正しく機能している → **TestTransactionIsolation で検証済み**
- ✅ 全テスト成功（新規3テスト追加） → **67テスト全成功**

#### タスク 2 完了基準
- ✅ factory-boyが導入されている（pyproject.toml） → **完了**
- ✅ 最低2つのファクトリが実装されている → **3つ実装（Task, User, Product）**
- ✅ ファクトリを使用したテストが最低2つ追加されている → **4テスト追加**
- ✅ 全テスト成功（合計32テスト以上） → **67テスト成功**

**最終更新:** 2025-11-18  
**担当:** AI + jjjun  
**状態:** ✅ 完了
