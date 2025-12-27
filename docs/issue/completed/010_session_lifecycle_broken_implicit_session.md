# Issue #010: セッションライフサイクルが崩れる（暗黙セッション利用時の update/delete）

## ステータス
- **作成日**: 2025-12-27
- **完了日**: 2025-12-27
- **優先度**: 中（現状回避策あり）
- **複雑度**: 中
- **状態**: ✅ 完了（暗黙セッション経路でも update/delete が動作するよう修正し、回帰テストとドキュメントを更新）

## 問題説明

`update_endpoint` と `delete_endpoint` において、`session` パラメータを渡さない場合（暗黙的セッション利用時）、セッションのライフサイクル管理が壊れており、実運用では失敗する可能性が高い。

### 根本原因

`_fetch_model_by_lookup_async` / `_fetch_model_by_lookup` は以下の動作をする:

```python
async def _fetch_model_by_lookup_async(..., session: Any | None):
    if session is not None:
        repo = create_repository_instance(repository_class, session)
    else:
        async with _db_manager.get_async_session() as session:  # ← ここで開く
            repo = create_repository_instance(repository_class, session)
    # ← async with を抜けた時点でセッションは close() される
    model = await repo.get_by(...)  # ← ここは OK（まだブロック内）
    return repo, model  # ← 閉じたセッションを持つ repo を返す
```

`update_endpoint` / `delete_endpoint` のラッパーは:

```python
async def async_wrapper(*args, **kwargs):
    session = kwargs.get("session")
    repo, model = await _fetch_model_by_lookup_async(...)  # ← 閉じたセッションの repo が返る
    # ... 更新処理 ...
    await repo.save(model)  # ← 閉じたセッションで save しようとする ❌
```

### 影響範囲

| デコレータ | 暗黙セッション | 理由 |
|---------|------------|------|
| `list_endpoint` | ✅ 動作する | `with` ブロック内で完結 |
| `read_endpoint` | ✅ 動作する | `with` ブロック内で完結 |
| `create_endpoint` | ✅ 動作する | `with` を使わず全体ラップ |
| `update_endpoint` | ❌ **動作しない** | `with` 外で `save()` |
| `delete_endpoint` | ❌ **動作しない** | `with` 外で `remove()` |

### なぜ今まで問題にならなかったか

1. **単体テスト**: Mock を使用しているため、実際のセッション管理は検証されない
2. **統合テスト**: 明示的に `session` パラメータを渡しているため問題が発生しない
3. **ドキュメント**: 「必ず session を渡すこと」を推奨している

## 期待される動作

暗黙的セッションを使用した場合でも、`update_endpoint` と `delete_endpoint` が正しく動作すること。

```python
@update_endpoint(UserRepository, lookup_field="id")
def update_user(user_id: int, user_data: UserUpdate):
    pass  # ← session パラメータを渡さなくても動作すべき
```

または、暗黙的セッションを完全に禁止し、エラーメッセージで明示すること。

## 実装計画

### Option A: update/delete のラッパー全体を with で囲む（推奨）

```python
async def async_wrapper(*args, **kwargs):
    session = kwargs.get("session")
    
    if session is not None:
        repo, model = await _fetch_model_by_lookup_async(...)
        # ... 更新処理 ...
        await repo.save(model)
    else:
        async with _db_manager.get_async_session() as session:
            repo, model = await _fetch_model_by_lookup_async(..., session)
            # ... 更新処理 ...
            await repo.save(model)
```

**メリット**:
- 暗黙的セッションが動作するようになる
- API の一貫性が保たれる
- 後方互換性あり

**デメリット**:
- コードの重複が増える

### Option B: 暗黙的セッションを完全に禁止

```python
async def async_wrapper(*args, **kwargs):
    session = kwargs.get("session")
    if session is None:
        raise RuntimeError(
            "update_endpoint requires explicit session parameter. "
            "Use Depends(get_db_session) to inject session."
        )
```

**メリット**:
- シンプルで明確
- 実運用での失敗を防げる
- 現在の推奨パターンと一致

**デメリット**:
- API の一貫性がない（list/read は暗黙可）
- Breaking Change

### Option C: _fetch_model_by_lookup が with を使わない（大規模リファクタリング）

セッション管理を呼び出し側に完全に委譲する。

**メリット**:
- 最も明確な責任分離
- セッションライフサイクルが追いやすい

**デメリット**:
- 大規模な変更が必要
- read_endpoint の動作も変わる

## 完了基準

- [x] 修正方針を決定（A を採用）
- [x] 実装完了
- [x] 暗黙的セッションのテストケース追加
- [x] 既存のテストが全てパス
- [x] ドキュメント更新
- [x] 検証スクリプト (`test_session_lifecycle.py`) を統合テストに組み込み

## 解決方法（実装済み）

- **採用した方針**: Option A（update/delete ラッパーを `_db_manager` の with/async with で囲む）
- **修正内容**
  - `update_endpoint` / `delete_endpoint` が `session=None` の場合、自前で `_db_manager` からセッションを取得してラッパー全体を実行し、`save()` / `remove()` 時に閉じたセッションを使わないように変更
  - ラッパー内の重複コードを関数に分離し、同期/非同期の両方で一貫したバリデーションと更新ロジックを適用
- **テスト**
  - 新規統合テスト `tests/integration_tests/test_session_lifecycle_endpoints.py` を追加し、同期/非同期両方で暗黙セッションの update/delete が動作することを検証
- **ドキュメント**
  - `docs/guides/session_management_update.md` に暗黙セッション修正の追記（update/delete が自動でセッションを開くことを明記）

## 検証

検証スクリプト: `test_session_lifecycle.py`

```bash
$ python test_session_lifecycle.py

TEST 2: session パラメータが提供されない場合（問題のケース）
  [SYNC] Session 2110049188320 opened
  [SYNC] Session 2110049188320 closed  ← with を抜けた時点で閉じる
  
[SYNC] Calling repo.save() OUTSIDE 'with' block
[SYNC] repo.session.is_closed: True  ← 閉じたセッションを使っている
```

実行結果: **session=None の場合、セッションが閉じた後に save() が呼ばれることを確認**

## 関連ドキュメント

- [src/fast_domain/endpoints/base.py](../../../src/fast_domain/endpoints/base.py#L87-L146) - `_fetch_model_by_lookup` 実装
- [src/fast_domain/endpoints/update.py](../../../src/fast_domain/endpoints/update.py) - `update_endpoint` 実装
- [src/fast_domain/endpoints/delete.py](../../../src/fast_domain/endpoints/delete.py) - `delete_endpoint` 実装
- [docs/guides/decorators/README.md](../../guides/decorators/README.md#L17) - session 対応の説明
- [test_session_lifecycle.py](../../../test_session_lifecycle.py) - 検証スクリプト

## 関連 Issue

なし

## 備考

### 現在の回避策

ドキュメントで「必ず session を渡すこと」を推奨しているため、実運用では問題が発生しにくい:

```python
@update_endpoint(UserRepository, lookup_field="id")
def update_user(
    user_id: int,
    user_data: UserUpdate,
    session: Session = Depends(get_db_session),  # ← 必須
):
    pass
```

### 設計の不整合

`list_endpoint` と `read_endpoint` は暗黙的セッションで動作するが、`update_endpoint` と `delete_endpoint` は動作しない。これは API の一貫性を欠いている。

### 優先度の理由

- 現状、回避策（明示的 session）で問題なく動作している
- ドキュメントで回避策を推奨している
- 既存のテストは全てパスしている
- 実運用での報告はない（推定）

ただし、API の一貫性とユーザビリティの観点から、中期的には修正すべき問題である。
