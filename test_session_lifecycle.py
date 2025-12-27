"""
セッションライフサイクル問題の検証テスト

指摘された問題:
_fetch_model_by_lookup_async / _fetch_model_by_lookup は
セッションを async with / with ブロック内で開き、
その外で repo.save / repo.remove を呼び出すため、
セッションが閉じた後に保存・削除しようとする。
"""

import asyncio
from unittest.mock import Mock, AsyncMock, patch, MagicMock
from contextlib import contextmanager, asynccontextmanager
import inspect


# シミュレートしたコード（実際のbase.pyから）
def simulate_fetch_model_by_lookup(session_param):
    """同期版のfetch実装をシミュレート"""
    print(f"[SYNC] session parameter: {session_param}")

    if session_param is not None:
        # session が渡された場合は、そのセッションを使う
        print(f"[SYNC] Using provided session: {id(session_param)}")
        session = session_param
        repo = Mock()
        repo.session = session
    else:
        # session が渡されない場合、with ブロックで新しいセッションを作る
        print("[SYNC] Creating new session in 'with' block")

        @contextmanager
        def get_sync_session():
            new_session = Mock()
            new_session.id = id(new_session)
            new_session.is_closed = False
            print(f"  [SYNC] Session {new_session.id} opened")
            try:
                yield new_session
            finally:
                new_session.is_closed = True
                print(f"  [SYNC] Session {new_session.id} closed")

        with get_sync_session() as session:
            print(f"[SYNC] Inside 'with' block, session: {id(session)}")
            repo = Mock()
            repo.session = session

    model = Mock()
    print(f"[SYNC] Returning repo (session: {id(repo.session)}), model")
    return repo, model


async def simulate_fetch_model_by_lookup_async(session_param):
    """非同期版のfetch実装をシミュレート"""
    print(f"[ASYNC] session parameter: {session_param}")

    if session_param is not None:
        # session が渡された場合は、そのセッションを使う
        print(f"[ASYNC] Using provided session: {id(session_param)}")
        session = session_param
        repo = Mock()
        repo.session = session
    else:
        # session が渡されない場合、async with ブロックで新しいセッションを作る
        print("[ASYNC] Creating new session in 'async with' block")

        @asynccontextmanager
        async def get_async_session():
            new_session = Mock()
            new_session.id = id(new_session)
            new_session.is_closed = False
            print(f"  [ASYNC] Session {new_session.id} opened")
            try:
                yield new_session
            finally:
                new_session.is_closed = True
                print(f"  [ASYNC] Session {new_session.id} closed")

        async with get_async_session() as session:
            print(f"[ASYNC] Inside 'async with' block, session: {id(session)}")
            repo = Mock()
            repo.session = session

    model = Mock()
    print(f"[ASYNC] Returning repo (session: {id(repo.session)}), model")
    return repo, model


def simulate_update_endpoint_sync_wrapper(session_param):
    """update_endpoint デコレータの同期ラッパーをシミュレート"""
    print("\n=== UPDATE ENDPOINT (SYNC) - WITHOUT SESSION ===")
    print(f"Request parameter 'session': {session_param}")

    # _fetch_model_by_lookup を呼び出す
    repo, model = simulate_fetch_model_by_lookup(session_param)

    # withブロックの外で repo.save を呼び出す
    print(f"\n[SYNC] Calling repo.save() OUTSIDE 'with' block")
    print(f"[SYNC] repo.session.is_closed: {getattr(repo.session, 'is_closed', 'N/A')}")
    repo.save = Mock()
    repo.save(model)
    print(f"[SYNC] repo.save() called")


async def simulate_update_endpoint_async_wrapper(session_param):
    """update_endpoint デコレータの非同期ラッパーをシミュレート"""
    print("\n=== UPDATE ENDPOINT (ASYNC) - WITHOUT SESSION ===")
    print(f"Request parameter 'session': {session_param}")

    # _fetch_model_by_lookup_async を呼び出す
    repo, model = await simulate_fetch_model_by_lookup_async(session_param)

    # async withブロックの外で repo.save を呼び出す
    print(f"\n[ASYNC] Calling repo.save() OUTSIDE 'async with' block")
    print(f"[ASYNC] repo.session.is_closed: {getattr(repo.session, 'is_closed', 'N/A')}")
    repo.save = AsyncMock()
    await repo.save(model)
    print(f"[ASYNC] repo.save() called")


def test_with_session_provided():
    """session が提供された場合のテスト（正常動作）"""
    print("\n" + "="*70)
    print("TEST 1: session パラメータが提供された場合")
    print("="*70)

    provided_session = Mock()
    provided_session.id = id(provided_session)
    provided_session.is_closed = False

    simulate_update_endpoint_sync_wrapper(provided_session)
    print(f"\n✅ Result: Session {provided_session.id} は閉じられていない: {not provided_session.is_closed}")


def test_without_session():
    """session が提供されない場合のテスト（問題のケース）"""
    print("\n" + "="*70)
    print("TEST 2: session パラメータが提供されない場合（問題のケース）")
    print("="*70)

    simulate_update_endpoint_sync_wrapper(None)
    print("\n❌ Result: withブロックを抜けた後、セッションは閉じている")
    print("❌ この状態で repo.save() を呼んでも、閉じたセッションを使う")


async def test_async_with_session_provided():
    """非同期: session が提供された場合のテスト（正常動作）"""
    print("\n" + "="*70)
    print("TEST 3: 非同期 - session パラメータが提供された場合")
    print("="*70)

    provided_session = Mock()
    provided_session.id = id(provided_session)
    provided_session.is_closed = False

    await simulate_update_endpoint_async_wrapper(provided_session)
    print(f"\n✅ Result: Session {provided_session.id} は閉じられていない: {not provided_session.is_closed}")


async def test_async_without_session():
    """非同期: session が提供されない場合のテスト（問題のケース）"""
    print("\n" + "="*70)
    print("TEST 4: 非同期 - session パラメータが提供されない場合（問題のケース）")
    print("="*70)

    await simulate_update_endpoint_async_wrapper(None)
    print("\n❌ Result: async withブロックを抜けた後、セッションは閉じている")
    print("❌ この状態で await repo.save() を呼んでも、閉じたセッションを使う")


if __name__ == "__main__":
    print("\n" + "#"*70)
    print("# セッションライフサイクル問題の検証")
    print("#"*70)

    # 同期版テスト
    test_with_session_provided()
    test_without_session()

    # 非同期版テスト
    asyncio.run(test_async_with_session_provided())
    asyncio.run(test_async_without_session())

    print("\n" + "#"*70)
    print("# まとめ")
    print("#"*70)
    print("""
指摘された問題は正しい:

1. session パラメータが None の場合:
   - _fetch_model_by_lookup は with/async with ブロック内でセッションを作成
   - ブロックを抜けるとセッションは自動的に閉じる
   - しかし、repo オブジェクトは閉じたセッションへの参照を持ったまま返される

2. update_endpoint / delete_endpoint のラッパー:
   - _fetch_model_by_lookup から返された repo を使って
   - repo.save() / repo.remove() を呼び出す
   - この時点でセッションは既に閉じている

3. 結果:
   - 閉じたセッションに対してクエリを実行しようとする
   - 実運用では sqlalchemy.exc.InvalidRequestError などが発生する可能性が高い

4. 回避策（現状）:
   - リクエストハンドラで必ず session パラメータを渡す
   - これがドキュメントで強調されている理由

5. 根本的な問題:
   - 暗黙的セッション（session=None）をサポートしているように見えるが
   - update/delete では実際には動作しない
   - これは一貫性のない API デザイン
    """)
