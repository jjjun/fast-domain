# Async Support Technical Documentation

**目的**: fast-domain の非同期サポートの設計判断と技術的詳細を記録する

**対象読者**: fast-domain の改善・拡張を行う開発者、AI エージェント

---

## 📚 目次

1. [概要](#概要)
2. [設計判断](#設計判断)
3. [実装詳細](#実装詳細)
4. [制約と制限事項](#制約と制限事項)
5. [将来の改善案](#将来の改善案)
6. [参考資料](#参考資料)

---

## 概要

### 背景

fast-domain は当初、同期専用として設計されていました。しかし、以下の要求から非同期サポートが必要になりました：

1. **FastAPI Users v13**: 完全非同期に移行（同期サポート削除）
2. **repom v2.0**: `AsyncBaseRepository` の追加
3. **高並行性**: I/O バウンドな処理での性能向上
4. **モダンな開発**: FastAPI のベストプラクティスが非同期推奨

### 設計目標

1. **破壊的変更なし**: 既存の同期コードは変更不要
2. **単一のデコレータ**: 同期・非同期で別々のデコレータを提供しない
3. **自動判定**: ユーザーは関数を `async def` にするだけ
4. **メンテナンス性**: コードの重複を最小限に
5. **テスト容易性**: 既存のテストが全てパスする

---

## 設計判断

### なぜランタイム判定を選んだか

**検討したアプローチ:**

#### Option A: 完全分離（2倍のコード）

```python
# 同期版
@list_endpoint(TaskRepository)
def read_tasks(...):
    pass

# 非同期版
@async_list_endpoint(TaskRepository)  # 別のデコレータ
async def read_tasks(...):
    pass
```

**メリット:**
- ✅ 型安全性が完璧
- ✅ 明確な区別

**デメリット:**
- ❌ コードが2倍（メンテナンスコスト2倍）
- ❌ ユーザーが2つのデコレータを覚える必要
- ❌ ドキュメントも2倍

**結論:** 却下（メンテナンスコストが高すぎる）

---

#### Option B: 非同期一本化

```python
# 全て非同期に統一
@list_endpoint(TaskRepository)
async def read_tasks(...):
    pass
```

**メリット:**
- ✅ コードが1つ
- ✅ モダンなアプローチ

**デメリット:**
- ❌ 既存の同期コード（mine-py など）が全て壊れる
- ❌ 破壊的変更
- ❌ 移行コストが高い

**結論:** 却下（破壊的変更は許容できない）

---

#### Option C: ランタイム判定（選択）⭐

```python
# 単一のデコレータで両対応
@list_endpoint(TaskRepository)
def read_tasks(...):  # 同期
    pass

@list_endpoint(TaskRepository)
async def read_tasks(...):  # 非同期
    pass
```

**メリット:**
- ✅ 単一のデコレータ
- ✅ 既存コードへの影響ゼロ
- ✅ ユーザーは `async def` にするだけ
- ✅ 段階的移行が可能
- ✅ コード増加率は約50%（2倍ではない）

**デメリット:**
- 🟡 型ヒントがやや複雑
- 🟡 デバッグ時に内部を理解する必要

**結論:** 採用（バランスが最も良い）

---

### なぜ Repository の型で判定しないのか

**検討案:**

```python
from repom.async_base_repository import AsyncBaseRepository

def create_endpoint(repository_class):
    if issubclass(repository_class, AsyncBaseRepository):
        # 強制的に async wrapper を返す
        async def async_wrapper(...):
            ...
    else:
        # 同期 wrapper を返す
        def sync_wrapper(...):
            ...
```

**問題点:**

1. **Python の制約と矛盾**
   - `await` は `async def` の外では使えない
   - Repository が非同期でも、関数が `def` なら `await` できない

2. **FastAPI との不整合**
   - FastAPI は関数の型（`async def` か）で実行方法を決定
   - Repository の型では判定しない

3. **エラーが分かりにくい**
   - Repository は非同期なのに関数が `def` → 実行時エラー
   - エラーメッセージが不明瞭

**結論:** 関数の型で判定する方が自然

---

## 実装詳細

### デコレータのランタイム判定

#### 基本パターン

```python
def create_endpoint(repository_class, ...):
    def decorator(func):
        if inspect.iscoroutinefunction(func):
            # async def → 非同期版
            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                session = kwargs.get('session')
                repo = repository_class(session=session)
                
                # await を使う
                item = await repo.dict_save(payload.model_dump())
                
                return result
            return async_wrapper
        else:
            # def → 同期版
            @wraps(func)
            def sync_wrapper(*args, **kwargs):
                session = kwargs.get('session')
                repo = repository_class(session=session)
                
                # 同期呼び出し
                item = repo.dict_save(payload.model_dump())
                
                return result
            return sync_wrapper
    return decorator
```

#### 共通ロジックの抽出

重複を減らすため、共通ロジックをヘルパー関数に抽出：

```python
def _extract_payload(func_sig, kwargs):
    """ペイロード抽出（同期・非同期共通）"""
    param_names = list(func_sig.parameters.keys())
    return kwargs.get(param_names[0])

def _handle_integrity_error(repo, unique_fields):
    """エラーハンドリング（同期・非同期共通）"""
    if unique_fields:
        field_name = unique_fields[0]
        detail = f"{repo.model.__name__} with this {field_name} already exists"
    else:
        detail = f"Duplicate {repo.model.__name__.lower()} detected"
    raise HTTPException(status_code=400, detail=detail)
```

これにより、コード増加率を約50%に抑制。

### find_and_serialize の分離

当初は単一の関数で `is_async` パラメータを使う案を検討：

```python
# 案A: 単一の関数（却下）
async def find_and_serialize(..., is_async: bool):
    if is_async:
        result = await repo.find(...)
    else:
        result = repo.find(...)
    return result
```

**問題点:**
- 常に `async def` なので、同期版で呼ぶとコルーチンが返る
- `is_async=False` でも `await` が必要

**採用した解決策:**
- `find_and_serialize` (同期版) と `async_find_and_serialize` (非同期版) を分離
- デコレータ内で適切な関数を呼ぶ

```python
# decorators.py
if inspect.iscoroutinefunction(func):
    result = await async_find_and_serialize(...)  # 非同期版
else:
    result = find_and_serialize(...)  # 同期版
```

### _fetch_model_by_lookup の分離

同様に、`_fetch_model_by_lookup` も同期・非同期で分離：

```python
# 同期版
def _fetch_model_by_lookup(...) -> tuple[Any, Any]:
    repo = repository_class(session=session)
    model = repo.get_by(lookup_field, lookup_value, single=True)
    return repo, model

# 非同期版
async def _fetch_model_by_lookup_async(...) -> tuple[Any, Any]:
    repo = repository_class(session=session)
    model = await repo.get_by(lookup_field, lookup_value, single=True)
    return repo, model
```

---

## 制約と制限事項

### 1. Repository と関数の型の不一致

**問題:**

```python
# 非同期 Repository + 同期関数 → エラー
@create_endpoint(TaskRepository)  # AsyncBaseRepository
def create_task(...):  # 普通の def
    pass  # 実行時エラー
```

**理由:**
- デコレータは関数の型（`def`）で同期版を選択
- Repository は非同期なので `await` が必要だが、同期ラッパー内では `await` できない

**対策:**
- ドキュメントで明記
- 適切なエラーメッセージ（将来的に追加）

### 2. Session 型の混在

**問題:**

```python
# AsyncSession + BaseRepository → エラー
def endpoint(session: AsyncSession = Depends(get_async_db_session)):
    repo = TaskRepository(session)  # BaseRepository (同期版)
    repo.find()  # エラー
```

**理由:**
- `AsyncSession` は `query` 属性を持たない
- 同期版の Repository は `session.query()` を使う

**対策:**
- ドキュメントで「Session 型と Repository 型を一致させる」を明記

### 3. テストでの Mock

**問題:**

```python
# Mock が非同期を返さない
mock_repo.find.return_value = [task1, task2]
result = await endpoint()  # RuntimeWarning
```

**解決策:**

```python
from unittest.mock import AsyncMock

mock_repo.find = AsyncMock(return_value=[task1, task2])
result = await endpoint()  # OK
```

### 4. Optional Result Pattern との併用

**問題:**

```python
# 結果パラメータは同期・非同期共通
@create_endpoint(TaskRepository)
async def create_task(payload: TaskCreate, _created_result: dict = None):
    # _created_result は同期・非同期で同じ構造
    pass
```

**制約:**
- 結果パラメータ自体は非同期化できない（dict は同期オブジェクト）
- ユーザーの処理が非同期の場合、関数内で `await` を使う

**対策:**
- ドキュメントで説明
- サンプルコードを提供

---

## 将来の改善案

### 1. 型ヒントの改善

**現状:**

```python
def create_endpoint(
    repository_class: type,
    ...
) -> Callable:  # 戻り値の型が不明確
    ...
```

**改善案:**

```python
from typing import overload, Union

@overload
def create_endpoint(
    repository_class: type[BaseRepository],
    ...
) -> Callable[..., dict]:
    ...

@overload
def create_endpoint(
    repository_class: type[AsyncBaseRepository],
    ...
) -> Callable[..., Awaitable[dict]]:
    ...
```

### 2. Repository 型のバリデーション

**現状:** Repository の型チェックなし

**改善案:**

```python
def create_endpoint(repository_class, ...):
    def decorator(func):
        # 型チェック
        if inspect.iscoroutinefunction(func):
            if not issubclass(repository_class, AsyncBaseRepository):
                raise TypeError(
                    f"async def requires AsyncBaseRepository, "
                    f"but got {repository_class.__name__}"
                )
        else:
            if not issubclass(repository_class, BaseRepository):
                raise TypeError(
                    f"def requires BaseRepository, "
                    f"but got {repository_class.__name__}"
                )
        ...
```

### 3. デバッグ用のログ

**現状:** どちらのラッパーが使われたか不明

**改善案:**

```python
import logging

logger = logging.getLogger(__name__)

def create_endpoint(repository_class, ...):
    def decorator(func):
        if inspect.iscoroutinefunction(func):
            logger.debug(f"Using async wrapper for {func.__name__}")
            ...
        else:
            logger.debug(f"Using sync wrapper for {func.__name__}")
            ...
```

### 4. パフォーマンス最適化

**現状:** `inspect.iscoroutinefunction()` を毎回呼び出し

**改善案:** デコレート時に1回だけ判定（現在の実装で既に対応済み）

### 5. エラーメッセージの改善

**現状:** 実行時エラーが分かりにくい

**改善案:**

```python
try:
    item = await repo.dict_save(...)
except AttributeError as e:
    if "await" in str(e):
        raise TypeError(
            f"Repository '{repository_class.__name__}' appears to be async, "
            f"but function '{func.__name__}' is not async. "
            f"Change 'def' to 'async def'."
        ) from e
    raise
```

---

## 参考資料

### 他のプロジェクトのアプローチ

#### httpx (Recommended)

- 同期版: `httpx.Client`
- 非同期版: `httpx.AsyncClient`
- 内部ロジックは共通化

**fast-domain への適用:**
- デコレータは単一だが、内部で同期・非同期のヘルパーを呼び分け
- 共通ロジックはヘルパー関数に抽出

#### SQLAlchemy 2.0

- 同期版: `Session`
- 非同期版: `AsyncSession`
- 完全分離（互換性なし）

**fast-domain への適用:**
- repom が同様に `BaseRepository` と `AsyncBaseRepository` を提供
- fast-domain はその上のラッパー層として自動判定を提供

#### FastAPI Users

- v13 で完全非同期に移行
- 同期サポートを削除

**fast-domain への適用:**
- 同期サポートは維持（破壊的変更を避ける）
- 非同期を追加で提供

#### Tortoise ORM

- 完全非同期専用
- 同期版なし

**fast-domain への適用:**
- fast-domain は同期・非同期両対応を維持

### Python の async/await 仕様

- [PEP 492 – Coroutines with async and await syntax](https://peps.python.org/pep-0492/)
- [PEP 525 – Asynchronous Generators](https://peps.python.org/pep-0525/)

### FastAPI のベストプラクティス

- [FastAPI Async SQL Databases](https://fastapi.tiangolo.com/advanced/async-sql-databases/)
- [Async Dependencies](https://fastapi.tiangolo.com/tutorial/dependencies/dependencies-in-path-operation-decorators/)

---

## まとめ

### 設計判断のポイント

1. **ランタイム判定** を採用（単一デコレータで同期・非同期両対応）
2. **関数の型で判定**（`async def` かどうか）
3. **Repository の型ではなく関数の型** で判定
4. **共通ロジックを抽出** してコード重複を最小化
5. **破壊的変更なし** を最優先

### トレードオフ

| アプローチ | メリット | デメリット | 採用 |
|-----------|---------|-----------|-----|
| 完全分離 | 型安全、明確 | コード2倍、メンテナンス2倍 | ❌ |
| 非同期一本化 | コード1つ、モダン | 破壊的変更 | ❌ |
| ランタイム判定 | 単一デコレータ、既存コード影響なし | 型ヒントやや複雑 | ✅ |

### 将来の改善

- 型ヒントの改善（`@overload`）
- Repository 型のバリデーション
- エラーメッセージの改善
- デバッグ用ログの追加

---

## 関連ドキュメント

- **[Async Support Guide](../guides/async_support_guide.md)**: ユーザー向けガイド
- **[Decorators Guide](../guides/decorators/README.md)**: デコレータの基本
- **[repom Async Repository Guide](../../submod/repom/docs/guides/async_repository_guide.md)**: AsyncBaseRepository の詳細

---

**最終更新**: 2025-12-22  
**作成者**: AI Agent  
**バージョン**: 1.0
