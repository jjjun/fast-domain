from unittest.mock import Mock

from fast_domain.assets.services.sync_item_persistence import (
    commit_and_return,
    rollback_mark_failure_and_return,
)


def test_commit_and_return_commits_before_after_commit():
    session = Mock()
    events = []

    result = commit_and_return(
        session,
        "ok",
        after_commit=lambda: events.append("after"),
    )

    assert result == "ok"
    session.commit.assert_called_once()
    assert events == ["after"]


def test_rollback_mark_failure_and_return_persists_failure_state():
    session = Mock()
    logger = Mock()
    marked = []
    exc = RuntimeError("boom")

    result = rollback_mark_failure_and_return(
        session,
        exc,
        logger=logger,
        log_message="failed: %s",
        log_args=(exc,),
        mark_failure=lambda error: marked.append(str(error)),
        result_factory=lambda error: {"message": str(error)},
    )

    session.rollback.assert_called_once()
    session.commit.assert_called_once()
    logger.error.assert_called_once_with("failed: %s", exc)
    assert marked == ["boom"]
    assert result == {"message": "boom"}


def test_rollback_mark_failure_and_return_rolls_back_failed_marker():
    session = Mock()
    session.commit.side_effect = RuntimeError("commit failed")
    logger = Mock()
    exc = RuntimeError("boom")

    result = rollback_mark_failure_and_return(
        session,
        exc,
        logger=logger,
        log_message="failed: %s",
        log_args=(exc,),
        mark_failure=lambda _: None,
        result_factory=lambda error: str(error),
    )

    assert session.rollback.call_count == 2
    assert result == "boom"


def test_rollback_mark_failure_and_return_can_skip_initial_rollback():
    session = Mock()
    exc = RuntimeError("boom")

    rollback_mark_failure_and_return(
        session,
        exc,
        logger=Mock(),
        log_message="failed: %s",
        log_args=(exc,),
        mark_failure=lambda _: None,
        result_factory=lambda error: str(error),
        rollback_before_mark=False,
    )

    session.rollback.assert_not_called()
    session.commit.assert_called_once()
