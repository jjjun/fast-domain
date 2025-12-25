# FastAPI Integration Guide

## Database Session Management

### Development (Production)

```python
from fastapi import Depends
from sqlalchemy.orm import Session
from repom.database import get_db_session

@router.get("/items")
def list_items(session: Session = Depends(get_db_session)):
    repo = ItemRepository(session=session)
    return repo.find()
```

### Testing

```python
from fast_domain import create_app
from fast_domain.testing import create_test_client
from repom.database import get_db_session

def test_list_items(db_test):
    app = create_app(routers=[item_router])
    client = create_test_client(app, db_test)  # get_db_session が db_test に置き換わる

    response = client.get("/items")
    assert response.status_code == 200
```

### How It Works

1. `get_db_session()` は本番環境ではリクエストごとに新しい Session を生成します。
2. `create_test_client()` は依存性を上書きし、テスト時には常に `db_test` を返します。
3. エンドポイント内の Repository や Service は同じ `db_test` を共有するため、
   テストデータが確実に参照できます。
4. `db_test` は repom の Transaction Rollback により、テスト終了時に自動ロールバックされます。

### Best Practices

- **デフォルト:** `create_test_client(app, db_test)` を使っておけば、
  FastAPI の `Depends(get_db_session)` は自動的に置き換わります。
- **カスタム依存:** 別のセッション依存を使う場合は
  `create_test_client(app, db_test, session_dependency=get_custom_session)` と指定します。
- **pytest フィクスチャ:** より簡潔に書く場合は
  `test_client_factory` または `api_client` フィクスチャを利用してください。

### Architecture Diagram

```
┌─────────────────────────────────────┐
│ Production                          │
├─────────────────────────────────────┤
│ Request → get_db_session()          │
│         → New Session               │
│         → Repository(session)       │
│         → Business Logic            │
│         → Response                  │
└─────────────────────────────────────┘

┌─────────────────────────────────────┐
│ Testing                             │
├─────────────────────────────────────┤
│ TestClient → get_db_session()       │
│            ↓ (overridden)           │
│            → db_test (fixture)      │
│            → Repository(session)    │
│            → Business Logic         │
│            → Response               │
│                                     │
│ db_test: Transaction Rollback       │
│          Data isolated per test     │
└─────────────────────────────────────┘
```
