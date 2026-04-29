from fast_domain.assets.services.bounded_parallel import (
    normalize_parallelism,
    run_bounded_in_order,
)


def test_normalize_parallelism_has_minimum_one():
    assert normalize_parallelism(None) == 1
    assert normalize_parallelism(0) == 1
    assert normalize_parallelism(3) == 3


def test_run_bounded_in_order_preserves_order_and_captures_errors():
    def worker(value: int) -> str:
        if value == 2:
            raise RuntimeError("failed")
        return str(value)

    outcomes = run_bounded_in_order([1, 2, 3], worker, max_workers=2)

    assert [outcome.value for outcome in outcomes] == ["1", None, "3"]
    assert isinstance(outcomes[1].error, RuntimeError)
