"""Unit tests for BalancedBatchMixin."""

import pytest

from fast_domain.assets.services._balanced_batch_mixin import BalancedBatchMixin


class _Item:
    def __init__(self, value: str):
        self.value = value


class _Result:
    def __init__(self, value: str, forced: bool):
        self.value = value
        self.forced = forced


class _ConcreteService(BalancedBatchMixin[_Item, _Result]):
    """Minimal concrete implementation for testing."""

    def __init__(self, new_items: list[_Item], stale_items: list[_Item]):
        self._new_items = new_items
        self._stale_items = stale_items
        self.list_candidates_calls: list[tuple[str, int]] = []
        self.process_one_calls: list[tuple[_Item, bool]] = []

    def _list_candidates(self, mode: str, limit: int) -> list[_Item]:
        self.list_candidates_calls.append((mode, limit))
        items = self._new_items if mode == "new" else self._stale_items
        return items[:limit]

    def _process_one(self, item: _Item, *, force: bool = False) -> _Result:
        self.process_one_calls.append((item, force))
        return _Result(value=item.value, forced=force)


class _ForceIgnoringService(BalancedBatchMixin[int, str]):
    """Service where force is meaningless — ignores the parameter."""

    def _list_candidates(self, mode: str, limit: int) -> list[int]:
        return list(range(limit))

    def _process_one(self, item: int, *, force: bool = False) -> str:
        # force intentionally ignored
        return f"item-{item}"


class _ContextService(BalancedBatchMixin[int, str]):
    def _list_candidates(self, mode: str, limit: int) -> list[int]:
        return list(range(limit))

    def _process_one(
        self,
        item: int,
        *,
        force: bool = False,
        source: str = "default",
    ) -> str:
        return f"{source}:{item}:{force}"


# --- process_balanced ---


def test_process_balanced_calls_list_candidates_with_new_and_stale():
    new_items = [_Item("n1"), _Item("n2")]
    stale_items = [_Item("s1"), _Item("s2")]
    service = _ConcreteService(new_items, stale_items)

    service.process_balanced(limit=4)

    modes = [call[0] for call in service.list_candidates_calls]
    assert "new" in modes
    assert "stale" in modes


def test_process_balanced_returns_all_processed_results():
    new_items = [_Item("n1"), _Item("n2")]
    stale_items = [_Item("s1"), _Item("s2")]
    service = _ConcreteService(new_items, stale_items)

    results = service.process_balanced(limit=4)

    assert len(results) == 4
    values = {r.value for r in results}
    assert values == {"n1", "n2", "s1", "s2"}


def test_process_balanced_passes_force_to_process_one():
    new_items = [_Item("n1")]
    service = _ConcreteService(new_items, [])

    results = service.process_balanced(limit=2, force=True)

    assert all(r.forced for r in results)


def test_process_balanced_default_force_is_false():
    service = _ConcreteService([_Item("x")], [])

    results = service.process_balanced(limit=2)

    assert all(not r.forced for r in results)


def test_process_balanced_allocates_half_to_new_items():
    """new_quota = limit // 2; with limit=4, new gets 2, stale gets remaining."""
    new_items = [_Item("n1"), _Item("n2"), _Item("n3")]
    stale_items = [_Item("s1"), _Item("s2"), _Item("s3")]
    service = _ConcreteService(new_items, stale_items)

    results = service.process_balanced(limit=4)

    new_values = {r.value for r in results if r.value.startswith("n")}
    stale_values = {r.value for r in results if r.value.startswith("s")}
    assert len(new_values) == 2
    assert len(stale_values) == 2


def test_process_balanced_fills_stale_when_new_items_are_few():
    """When new items are fewer than new_quota, stale fills the remainder."""
    new_items = [_Item("n1")]  # only 1, quota=2
    stale_items = [_Item("s1"), _Item("s2"), _Item("s3")]
    service = _ConcreteService(new_items, stale_items)

    results = service.process_balanced(limit=4)

    # 1 new + 3 stale = 4
    assert len(results) == 4
    values = [r.value for r in results]
    assert values.count("n1") == 1
    assert sum(1 for v in values if v.startswith("s")) == 3


def test_process_balanced_with_no_stale_returns_only_new():
    new_items = [_Item("n1"), _Item("n2")]
    service = _ConcreteService(new_items, [])

    results = service.process_balanced(limit=4)

    assert len(results) == 2
    assert all(r.value.startswith("n") for r in results)


def test_process_balanced_raises_for_none_limit():
    service = _ConcreteService([], [])

    with pytest.raises((ValueError, TypeError)):
        service.process_balanced(limit=None)  # type: ignore[arg-type]


# --- force-ignoring pattern ---


def test_force_ignoring_service_works_with_process_balanced():
    """Services that ignore force (e.g. future AssetVerificationService) work correctly."""
    service = _ForceIgnoringService()

    results = service.process_balanced(limit=4, force=True)

    assert len(results) == 4
    assert all(r.startswith("item-") for r in results)


def test_process_balanced_passes_extra_process_context():
    service = _ContextService()

    results = service.process_balanced(limit=2, force=True, source="unit")

    assert results == ["unit:0:True", "unit:0:True"]


# --- NotImplementedError guard ---


def test_unimplemented_list_candidates_raises():
    mixin = BalancedBatchMixin()

    with pytest.raises(NotImplementedError):
        mixin._list_candidates("new", 5)


def test_unimplemented_process_one_raises():
    mixin = BalancedBatchMixin()

    with pytest.raises(NotImplementedError):
        mixin._process_one("item")
