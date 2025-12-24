# Fast Domain Testing Guide - クイックスタート

> 📘 **このドキュメントは**: 5分で fast-domain のテストを始めるためのクイックスタートガイドです  
> 📖 **次のステップ**: [基本ガイド](testing_guide.md) → [上級ガイド](testing_advanced.md)

---

## 📋 目次

1. [概要](#概要)
2. [最初のテスト](#最初のテスト)
3. [よく使うFixtures](#よく使うfixtures)
4. [次のステップ](#次のステップ)

---

## 概要

fast-domain は **repom** を基盤としたCRUDアプリケーションフレームワークです。

### テスト方針

- **Unit Tests**: Mock を使用した高速なロジックテスト
- **Integration Tests**: 実DBを使用した統合テスト（Transaction Rollback）
- **Test Data Management**: factory-boy による柔軟なテストデータ生成

### 依存関係

- **repom**: Transaction Rollback パターン、BaseModel、Repository
- **factory-boy**: テストデータファクトリ
- **pytest**: テストフレームワーク

---

## 最初のテスト

### Unit Test（Mock使用）

```python
# tests/unit_tests/test_decorators.py
from unittest.mock import MagicMock
import pytest

@pytest.fixture
def mock_repository():
    """Mock repository for testing decorator logic"""
    repo = MagicMock()
    repo.create.return_value = {"id": 1, "name": "test"}
    return repo

def test_create_endpoint(mock_repository):
    """デコレータのロジックをテスト（DB不要）"""
    from fast_domain.decorators import create_endpoint
    
    @create_endpoint()
    def create_user(data, repository=None):
        return repository.create(data)
    
    result = create_user({"name": "test"}, repository=mock_repository)
    assert result["id"] == 1
```

### Integration Test（実DB使用）

```python
# tests/integration_tests/test_crud.py
def test_user_crud_operations(db_test):
    """実DBを使ってCRUD操作をテスト"""
    from tests.fixtures.test_models.user import User
    
    # Create
    user = User(name="Test User", email="test@example.com")
    db_test.add(user)
    db_test.commit()
    
    # Read
    found = db_test.query(User).filter_by(email="test@example.com").first()
    assert found.name == "Test User"
    
    # Update
    found.name = "Updated User"
    db_test.commit()
    assert found.name == "Updated User"
    
    # Delete
    db_test.delete(found)
    db_test.commit()
    assert db_test.query(User).count() == 0
```

---

## よく使うFixtures

### db_test

**目的:** 実DBセッション（Transaction Rollback付き）

**使用例:**
```python
def test_database(db_test):
    """db_test を使った実DBテスト"""
    user = User(name="Test")
    db_test.add(user)
    db_test.commit()
    assert db_test.query(User).count() == 1
```

### mock_repository

**目的:** Repository のモック

**使用例:**
```python
def test_logic(mock_repository):
    """Mock を使ったロジックテスト"""
    mock_repository.find_by_id.return_value = {"id": 1}
    result = some_function(mock_repository)
    assert result["id"] == 1
```

### test_config

**目的:** 設定を一時的に変更

**使用例:**
```python
def test_with_config(test_config):
    """test_config で設定を変更"""
    test_config.some_setting = "test_value"
    # テスト終了後に自動的に元に戻る
```

---

## 次のステップ

### 🎯 次に読むべきドキュメント

1. **[Testing Guide（基本）](testing_guide.md)**  
   Fixtures、Factory、Mock vs Real DB の使い分けなど

2. **[Testing Advanced（上級）](testing_advanced.md)**  
   Async/Sync セッション管理、高度なテストパターンなど

3. **[Decorators Guide](decorators/README.md)**  
   デコレータの使い方と Optional Result Pattern

### 📊 テスト実行コマンド

```bash
# 全テスト実行
poetry run pytest -v

# カバレッジ付き
poetry run pytest --cov

# 単体テストのみ
poetry run pytest tests/unit_tests/ -v

# 統合テストのみ
poetry run pytest tests/integration_tests/ -v
```

### 🚀 テスト戦略の選択

```
テストを書く
    ↓
Mock or 実DB？
    ↓
┌─────────┴──────────┐
Mock               実DB
↓                  ↓
デコレータ         CRUD操作
ロジック           Transaction
エラー処理         DB制約
```

---

**最終更新:** 2025-12-24  
**バージョン:** 1.0.0
