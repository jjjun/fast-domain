import pytest

from fast_domain.utils.fetch import fetch_balanced


def test_fetch_balanced_splits_half_to_new_and_half_to_stale():
    def new_fn(n): return list(range(n))       # 常に n 件返す
    def stale_fn(n): return list(range(n))

    result = fetch_balanced(new_fn, stale_fn, limit=10)

    assert len(result) == 10


def test_fetch_balanced_fills_remaining_quota_with_stale_when_new_is_short():
    def new_fn(n): return [1, 2]              # limit/2=5 を渡されるが 2 件しか返さない
    def stale_fn(n): return list(range(n))    # 残り 8 枠

    result = fetch_balanced(new_fn, stale_fn, limit=10)

    assert len(result) == 10
    assert result[:2] == [1, 2]            # 新規が先頭
    assert len(result[2:]) == 8            # stale が補填


def test_fetch_balanced_uses_all_quota_for_new_when_stale_is_empty():
    def new_fn(n): return list(range(n))
    def stale_fn(n): return []                # stale なし

    result = fetch_balanced(new_fn, stale_fn, limit=10)

    assert len(result) == 5                # new_quota = half = 5、stale は補填なし


def test_fetch_balanced_stale_not_called_when_new_fills_entire_remaining():
    limit = 10
    # new_quota=5 → new_fn が limit 件返す → remaining=0 → stale_fn 呼ばれない
    called = {"stale": False}

    def stale_fn_spy(n):
        called["stale"] = True
        return []

    result = fetch_balanced(lambda n: list(range(limit)), stale_fn_spy, limit=limit)

    assert called["stale"] is False
    assert len(result) == limit  # new_fn が limit 件返したが new_quota=5 で打ち切られる


def test_fetch_balanced_stale_not_called_when_new_fills_all_remaining():
    limit = 4
    # new_quota = 2 → new 返す 2件、remaining = 2
    # stale_fn から 2 件追加 → 合計 4
    def new_fn(n): return list(range(n))
    def stale_fn(n): return list(range(100, 100 + n))

    result = fetch_balanced(new_fn, stale_fn, limit=limit)

    assert result == [0, 1, 100, 101]


def test_fetch_balanced_limit_1_gives_one_new_item():
    def new_fn(n): return ["new"]
    def stale_fn(n): return ["stale"] * n

    result = fetch_balanced(new_fn, stale_fn, limit=1)

    # half=0 → new_quota=1、new=["new"]、remaining=0
    assert result == ["new"]


def test_fetch_balanced_raises_for_zero_limit():
    with pytest.raises(ValueError, match="limit must be a positive integer"):
        fetch_balanced(lambda n: [], lambda n: [], limit=0)


def test_fetch_balanced_raises_for_negative_limit():
    with pytest.raises(ValueError, match="limit must be a positive integer"):
        fetch_balanced(lambda n: [], lambda n: [], limit=-1)


def test_fetch_balanced_raises_for_none_limit():
    with pytest.raises(ValueError, match="limit must be a positive integer"):
        fetch_balanced(lambda n: [], lambda n: [], limit=None)


def test_fetch_balanced_raises_for_float_limit():
    with pytest.raises(ValueError, match="limit must be a positive integer"):
        fetch_balanced(lambda n: [], lambda n: [], limit=5.0)
