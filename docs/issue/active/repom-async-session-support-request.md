# repom: Async Session サポートの追加依頼

## 概要

**依頼元:** fast-domain  
**依頼日:** 2025-12-20  
**優先度:** High  
**目的:** FastAPI Users との統合を改善し、非同期パフォーマンスを向上

---

## 背景

### 現状の問題

fast-domain は FastAPI Users を統合して認証機能を提供していますが、現在の repom は**同期セッションのみ**をサポートしています。

```python
# repom の現在の実装
def get_session() -> Session:  # 同期セッション
    """新しいセッションインスタンスを取得"""
    return sessionmaker(bind=engine)()

def get_db_session() -> Generator[Session, None, None]:  # 同期セッション
    """コンテキストマネージャ形式のセッション"""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
```

### FastAPI Users の要件

FastAPI Users v13.0+ は内部で `await session.execute()` を使用しており、**AsyncSession を推奨**しています。

```python
# FastAPI Users の内部実装（例）
async def get_user_by_email(self, email: str):
    statement = select(self.user_table).where(self.user_table.email == email)
    results = await self.session.execute(statement)  # ← await が必要
    return results.scalar_one_or_none()
```

### 現在の fast-domain の対応

同期セッションを使用しているため、FastAPI Users の非同期機能を活かせていません：

```python
# fast-domain/src/fast_domain/auth/manager.py
def get_user_db(session: Session = Depends(get_session)):  # 同期セッション
    yield SQLAlchemyUserDatabase(session, User)
```

**問題点:**
- ⚠️ FastAPI Users の非同期パフォーマンスを活かせない
- ⚠️ 大量リクエスト時のスケーラビリティに制限
- ⚠️ FastAPI の非同期エコシステムとの不整合

---

## 要望内容

### 求める機能

repom に **AsyncSession サポート**を追加してほしい：

1. **Async Engine の追加**
2. **Async Session Factory の追加**
3. **Async 版の get_session / get_db_session 関数**
4. **既存の同期 API との互換性維持**

---

## 提案する実装（参考）

### 1. Async Engine の追加

```python
# repom/db.py または repom/session.py
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# 既存の同期エンジン（そのまま）
engine = create_engine(config.db_url, **config.engine_kwargs)

# 新規: Async エンジン
async_db_url = config.db_url.replace('sqlite:///', 'sqlite+aiosqlite:///')  # SQLite の場合
async_engine = create_async_engine(async_db_url, **config.async_engine_kwargs)

# Async Session Factory
AsyncSessionLocal = sessionmaker(
    async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)
```

### 2. Async Session 取得関数

```python
# repom/session.py

async def get_async_session() -> AsyncSession:
    """新しい AsyncSession インスタンスを取得
    
    Returns:
        AsyncSession: 新しい非同期 SQLAlchemy セッション
    
    Note:
        このセッションは使用後に必ず close() を呼び出してください。
    
    Example:
        >>> session = await get_async_session()
        >>> try:
        >>>     result = await session.execute(select(User))
        >>>     await session.commit()
        >>> finally:
        >>>     await session.close()
    """
    return AsyncSessionLocal()


async def get_async_db_session() -> AsyncGenerator[AsyncSession, None]:
    """コンテキストマネージャ形式の AsyncSession を提供
    
    FastAPI の Depends と組み合わせて使用することを想定。
    トランザクション管理とセッションのクローズを自動的に行います。
    
    Yields:
        AsyncSession: 非同期 SQLAlchemy セッション
    
    Example:
        >>> # FastAPI での使用
        >>> @app.get("/users")
        >>> async def get_users(session: AsyncSession = Depends(get_async_db_session)):
        >>>     result = await session.execute(select(User))
        >>>     return result.scalars().all()
    """
    session = AsyncSessionLocal()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()
```

### 3. Async Test Fixtures（テスト用）

```python
# repom/conftest.py または repom/testing.py

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

@pytest_asyncio.fixture
async def async_db_test() -> AsyncGenerator[AsyncSession, None]:
    """テスト用の AsyncSession（Transaction Rollback パターン）
    
    各テストは独立したトランザクション内で実行され、
    テスト終了時に自動的にロールバックされます。
    
    Usage:
        @pytest.mark.asyncio
        async def test_create_user(async_db_test):
            user = User(name="test")
            async_db_test.add(user)
            await async_db_test.commit()
            await async_db_test.refresh(user)
            assert user.id is not None
    """
    connection = await async_engine.connect()
    transaction = await connection.begin()
    session = AsyncSessionLocal(bind=connection)
    
    try:
        yield session
    finally:
        await session.close()
        await transaction.rollback()
        await connection.close()
```

---

## 既存 API との互換性

**重要:** 既存の同期 API は**そのまま維持**してください。

```python
# 既存の同期 API（変更なし）
def get_session() -> Session:
    """同期セッション（既存）"""
    # ...

def get_db_session() -> Generator[Session, None, None]:
    """同期セッション（既存）"""
    # ...

# 新規の非同期 API
async def get_async_session() -> AsyncSession:
    """非同期セッション（新規）"""
    # ...

async def get_async_db_session() -> AsyncGenerator[AsyncSession, None]:
    """非同期セッション（新規）"""
    # ...
```

これにより、既存の repom ユーザー（同期コード）に影響を与えません。

---

## fast-domain での使用方法

repom に async サポートが追加されたら、fast-domain では以下のように使用します：

```python
# fast-domain/src/fast_domain/auth/manager.py
from typing import AsyncGenerator
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi_users.db import SQLAlchemyUserDatabase

from repom.session import get_async_db_session  # repom の async サポート
from fast_domain.auth.models import User

async def get_user_db(
    session: AsyncSession = Depends(get_async_db_session)
) -> AsyncGenerator[SQLAlchemyUserDatabase, None]:
    """非同期セッションを使用したユーザーDB依存関数"""
    yield SQLAlchemyUserDatabase(session, User)
```

---

## 期待される効果

### 1. パフォーマンス向上

- ✅ FastAPI の非同期処理を活かせる
- ✅ 大量の同時接続に対応可能
- ✅ I/O待機中に他のリクエストを処理

### 2. FastAPI Users との完全統合

- ✅ FastAPI Users の推奨実装に準拠
- ✅ 内部の非同期処理を活用
- ✅ 将来のバージョンアップに対応

### 3. エコシステムとの整合性

- ✅ FastAPI の非同期エコシステムと統一
- ✅ aiohttp, httpx などの非同期ライブラリと相性が良い
- ✅ モダンな Python 非同期パターンに準拠

### 4. 後方互換性の維持

- ✅ 既存の同期 API はそのまま
- ✅ 既存ユーザーに影響なし
- ✅ 段階的な移行が可能

---

## 技術的な詳細

### 必要な依存関係

```toml
# repom/pyproject.toml に追加
[tool.poetry.dependencies]
sqlalchemy = { version = "^2.0.0", extras = ["asyncio"] }
aiosqlite = "^0.20.0"  # SQLite 使用時
asyncpg = "^0.29.0"    # PostgreSQL 使用時（オプション）
aiomysql = "^0.2.0"    # MySQL 使用時（オプション）
```

### データベース URL の変換

```python
# 同期 → 非同期への変換例
sync_url = "sqlite:///./database.db"
async_url = "sqlite+aiosqlite:///./database.db"

sync_url = "postgresql://user:pass@localhost/db"
async_url = "postgresql+asyncpg://user:pass@localhost/db"

sync_url = "mysql://user:pass@localhost/db"
async_url = "mysql+aiomysql://user:pass@localhost/db"
```

### テストの互換性

```python
# 同期テスト（既存）
def test_create_user(db_test):
    user = User(name="test")
    db_test.add(user)
    db_test.commit()
    assert user.id is not None

# 非同期テスト（新規）
@pytest.mark.asyncio
async def test_create_user_async(async_db_test):
    user = User(name="test")
    async_db_test.add(user)
    await async_db_test.commit()
    await async_db_test.refresh(user)
    assert user.id is not None
```

---

## 実装スコープ

### Phase 1: 基本実装（必須）

- [ ] Async Engine の追加
- [ ] AsyncSessionLocal の追加
- [ ] `get_async_session()` 関数
- [ ] `get_async_db_session()` 関数
- [ ] 基本的なドキュメント

### Phase 2: テストサポート（重要）

- [ ] `async_db_test` fixture（Transaction Rollback パターン）
- [ ] 非同期テスト用のユーティリティ
- [ ] サンプルコードとテスト

### Phase 3: 高度な機能（将来）

- [ ] Async Repository パターン
- [ ] Async Transaction 管理
- [ ] Connection Pool 設定

---

## 参考資料

### SQLAlchemy 公式ドキュメント

- [Asynchronous I/O (asyncio)](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
- [AsyncSession API](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html#sqlalchemy.ext.asyncio.AsyncSession)

### FastAPI Users

- [SQLAlchemy AsyncSession Usage](https://fastapi-users.github.io/fastapi-users/12.1/configuration/databases/sqlalchemy/)

### 既存の実装例

- [FastAPI + SQLAlchemy Async Pattern](https://fastapi.tiangolo.com/tutorial/sql-databases/#note)

---

## タイムライン

| 優先度 | 項目 | 期限（希望） |
|-------|------|------------|
| 🔴 High | Phase 1 基本実装 | 2週間以内 |
| 🟡 Medium | Phase 2 テストサポート | 1ヶ月以内 |
| 🟢 Low | Phase 3 高度な機能 | 将来的に |

---

## 質問・相談

fast-domain 側で協力できることがあれば教えてください：

1. **実装のレビュー**: コードレビューや動作確認
2. **テストケース提供**: 実際のユースケースに基づくテスト
3. **ドキュメント作成**: 使用例やベストプラクティス

---

## まとめ

repom に AsyncSession サポートを追加することで：

- ✅ fast-domain の認証機能が FastAPI Users と完全統合
- ✅ 非同期パフォーマンスの向上
- ✅ モダンな Python 非同期パターンへの対応
- ✅ 既存ユーザーへの影響なし（後方互換性維持）

**fast-domain チームより、ご検討をお願いいたします。**

---

**連絡先:**
- プロジェクト: fast-domain
- 依頼日: 2025-12-20
- 関連 Issue: `docs/issue/active/fast-domain-auth-session-integration.md` (mine-py)
