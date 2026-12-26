"""How the asset maintenance tasks read `asset_ids`, `mode`, `kind` and selections."""

import pytest

from fast_domain.assets.services.retryable_kinds import RetryableKind
from fast_domain.assets.tasks.assets import (
    lifecycle,
    link,
    purge,
    restore,
    verification,
    youtube,
)
from fast_domain.assets.tasks.assets.common import (
    _parse_asset_ids,
    _parse_maintenance_mode,
)
from fast_domain.assets.tasks.assets.retry import _parse_retryable_kinds
from fast_domain.assets.tasks.assets.youtube import _parse_download_mode
from tests.unit_tests.assets._task_wiring import assert_task_call, invoke_task

_REQUIRED = "asset_ids is required"
_NOT_POSITIVE = "asset_ids must contain positive integers"
_MAINTENANCE_MODES = "mode must be one of: all, failed, new, stale"
_BALANCED_MODES = "mode must be one of: all, balanced, failed, new, stale"
_DOWNLOAD_MODES = "mode must be one of: all, failed, new"
_KINDS = (
    "kind must be one of: verification, link_site_check, link_screenshot_sync, "
    "youtube_thumbnail_sync, youtube_download"
)


def _not_an_integer(value: str) -> str:
    return f"invalid literal for int() with base 10: {value!r}"


def _assert_value_error(excinfo, message: str) -> None:
    assert type(excinfo.value) is ValueError
    assert str(excinfo.value) == message


_EXECUTORS = [
    "fast_domain.assets.tasks.assets.link._execute_check_link_sites",
    "fast_domain.assets.tasks.assets.link._execute_check_link_sites_balanced",
    "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots",
    "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots_balanced",
    "fast_domain.assets.tasks.assets.youtube._execute_sync_youtube_thumbnails",
    "fast_domain.assets.tasks.assets.youtube._execute_sync_youtube_thumbnails_balanced",
    "fast_domain.assets.tasks.assets.youtube._execute_download_youtube_assets",
    "fast_domain.assets.tasks.assets.youtube._execute_delete_youtube_downloads",
    "fast_domain.assets.tasks.assets.verification._execute_verify_assets",
    "fast_domain.assets.tasks.assets.verification._execute_verify_assets_balanced",
    "fast_domain.assets.tasks.assets.lifecycle._execute_purge_assets",
    "fast_domain.assets.tasks.assets.lifecycle._execute_restore_assets",
]


@pytest.fixture
def no_executor_runs(monkeypatch):
    """Fail the test when a task gets past its argument checks."""

    def unexpected_call(*args, **kwargs):
        raise AssertionError("the task ran although its arguments are invalid")

    for target in _EXECUTORS:
        monkeypatch.setattr(target, unexpected_call)


# --- asset_ids ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        pytest.param("1", [1], id="one-id"),
        pytest.param("1,2,3", [1, 2, 3], id="several-ids"),
        pytest.param(" 1 , 2 ,\t3\n", [1, 2, 3], id="whitespace-around-items"),
        pytest.param("1,,2", [1, 2], id="empty-item-inside"),
        pytest.param(",1,", [1], id="empty-items-at-the-ends"),
        pytest.param("1, ,2", [1, 2], id="blank-item-inside"),
        pytest.param("3,1,3", [3, 1, 3], id="duplicates-and-order-are-kept"),
        pytest.param("007", [7], id="leading-zeros"),
        pytest.param("+5", [5], id="explicit-plus-sign"),
        pytest.param("1_000", [1000], id="digit-group-underscore"),
        pytest.param(5, [5], id="integer-instead-of-text"),
    ],
)
def test_asset_ids_are_a_comma_separated_list_of_positive_integers(
    raw_value, expected
):
    assert _parse_asset_ids(raw_value) == expected


@pytest.mark.parametrize(
    ("raw_value", "message"),
    [
        pytest.param(None, _REQUIRED, id="none"),
        pytest.param("", _REQUIRED, id="empty"),
        pytest.param("  \t", _REQUIRED, id="blank"),
        pytest.param(",", _REQUIRED, id="only-a-comma"),
        pytest.param(" , , ", _REQUIRED, id="only-blank-items"),
        pytest.param("0", _NOT_POSITIVE, id="zero"),
        pytest.param("-1", _NOT_POSITIVE, id="negative"),
        pytest.param("1,0", _NOT_POSITIVE, id="zero-after-a-valid-id"),
        pytest.param("1,-2,3", _NOT_POSITIVE, id="negative-between-valid-ids"),
        pytest.param(0, _NOT_POSITIVE, id="integer-zero"),
        pytest.param("a", _not_an_integer("a"), id="word"),
        pytest.param("1,x", _not_an_integer("x"), id="word-after-a-valid-id"),
        pytest.param("1.5", _not_an_integer("1.5"), id="decimal"),
        pytest.param("1 2", _not_an_integer("1 2"), id="space-separated"),
        pytest.param("1;2", _not_an_integer("1;2"), id="semicolon-separated"),
        pytest.param("0,a", _NOT_POSITIVE, id="first-invalid-item-wins-zero"),
        pytest.param("a,0", _not_an_integer("a"), id="first-invalid-item-wins-word"),
        pytest.param([1, 2], _not_an_integer("[1"), id="list-instead-of-text"),
    ],
)
def test_invalid_asset_ids_are_rejected_with_the_reason(raw_value, message):
    with pytest.raises(ValueError) as excinfo:
        _parse_asset_ids(raw_value)

    _assert_value_error(excinfo, message)


_WITHOUT_ASSET_IDS = [
    pytest.param(
        link.check_sites,
        "fast_domain.assets.tasks.assets.link._execute_check_link_sites_balanced",
        {"limit": 50, "force": False},
        id="link-site",
    ),
    pytest.param(
        link.sync_screenshots,
        "fast_domain.assets.tasks.assets.link._execute_sync_link_screenshots_balanced",
        {"limit": 50, "force": False},
        id="link-screenshot",
    ),
    pytest.param(
        youtube.sync_thumbnails,
        "fast_domain.assets.tasks.assets.youtube"
        "._execute_sync_youtube_thumbnails_balanced",
        {"limit": 100, "force": False},
        id="youtube-thumbnail",
    ),
    pytest.param(
        youtube.download,
        "fast_domain.assets.tasks.assets.youtube._execute_download_youtube_assets",
        {"mode": "new", "limit": 10, "force": False},
        id="youtube-download",
    ),
    pytest.param(
        verification.verify,
        "fast_domain.assets.tasks.assets.verification._execute_verify_assets_balanced",
        {"limit": 100, "source": "manual"},
        id="asset-verification",
    ),
    pytest.param(
        purge,
        "fast_domain.assets.tasks.assets.lifecycle._execute_purge_assets",
        {"limit": None, "asset_ids": None, "retention_days": None},
        id="asset-purge",
    ),
]


@pytest.mark.parametrize(
    "blank_value",
    [
        pytest.param(None, id="none"),
        pytest.param("", id="empty"),
        pytest.param("   ", id="spaces"),
        pytest.param("\t\n", id="tab-and-newline"),
        pytest.param(0, id="integer-zero"),
    ],
)
@pytest.mark.parametrize(
    ("task", "patch_target", "expected_kwargs"), _WITHOUT_ASSET_IDS
)
def test_blank_asset_ids_select_by_mode_instead_of_by_id(
    monkeypatch, capsys, task, patch_target, expected_kwargs, blank_value
):
    assert_task_call(
        monkeypatch,
        task=task,
        patch_target=patch_target,
        body_kwargs={"asset_ids": blank_value},
        expected_kwargs=expected_kwargs,
    )


@pytest.mark.parametrize(
    ("raw_value", "message"),
    [
        pytest.param(",", _REQUIRED, id="only-a-comma"),
        pytest.param(" , ", _REQUIRED, id="only-blank-items"),
        pytest.param("0", _NOT_POSITIVE, id="zero"),
        pytest.param("1,-2", _NOT_POSITIVE, id="negative"),
        pytest.param("a", _not_an_integer("a"), id="word"),
        pytest.param("1,2x", _not_an_integer("2x"), id="word-after-a-valid-id"),
    ],
)
@pytest.mark.parametrize(
    "task",
    [
        pytest.param(link.check_sites, id="link-site"),
        pytest.param(link.sync_screenshots, id="link-screenshot"),
        pytest.param(youtube.sync_thumbnails, id="youtube-thumbnail"),
        pytest.param(youtube.download, id="youtube-download"),
        pytest.param(verification.verify, id="asset-verification"),
        pytest.param(purge, id="asset-purge"),
        pytest.param(restore, id="asset-restore"),
        pytest.param(youtube.delete_downloads, id="youtube-delete-downloads"),
    ],
)
def test_tasks_reject_invalid_asset_ids_with_the_reason(
    no_executor_runs, task, raw_value, message
):
    with pytest.raises(ValueError) as excinfo:
        invoke_task(task, {"asset_ids": raw_value})

    _assert_value_error(excinfo, message)


@pytest.mark.parametrize(
    "blank_value",
    [
        pytest.param(None, id="none"),
        pytest.param("", id="empty"),
        pytest.param("  \t", id="blank"),
    ],
)
def test_delete_downloads_requires_asset_ids(no_executor_runs, blank_value):
    with pytest.raises(ValueError) as excinfo:
        youtube.delete_downloads.body(None, asset_ids=blank_value)

    _assert_value_error(excinfo, _REQUIRED)


@pytest.mark.parametrize(
    "task",
    [
        pytest.param(youtube.delete_downloads, id="youtube-delete-downloads"),
        pytest.param(restore, id="asset-restore"),
    ],
)
def test_integer_zero_is_an_invalid_asset_id_not_a_missing_one(no_executor_runs, task):
    with pytest.raises(ValueError) as excinfo:
        invoke_task(task, {"asset_ids": 0})

    _assert_value_error(excinfo, _NOT_POSITIVE)


# --- order of the asset_ids and mode checks ----------------------------------


@pytest.mark.parametrize(
    "task",
    [
        pytest.param(link.check_sites, id="link-site"),
        pytest.param(link.sync_screenshots, id="link-screenshot"),
        pytest.param(youtube.sync_thumbnails, id="youtube-thumbnail"),
        pytest.param(youtube.download, id="youtube-download"),
        pytest.param(verification.verify, id="asset-verification"),
    ],
)
def test_invalid_asset_ids_are_reported_before_an_invalid_mode(
    no_executor_runs, task
):
    with pytest.raises(ValueError) as excinfo:
        invoke_task(task, {"asset_ids": "x", "mode": "bogus"})

    _assert_value_error(excinfo, _not_an_integer("x"))


def test_verify_checks_the_mode_even_when_asset_ids_are_given(no_executor_runs):
    with pytest.raises(ValueError) as excinfo:
        verification.verify(None, asset_ids="3,4", mode="bogus")

    _assert_value_error(excinfo, _BALANCED_MODES)


def test_purge_reports_invalid_asset_ids_before_an_invalid_limit(no_executor_runs):
    with pytest.raises(ValueError) as excinfo:
        purge.body(None, asset_ids="x", limit=-1, retention_days=-1)

    _assert_value_error(excinfo, _not_an_integer("x"))


# --- mode --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        pytest.param("new", "new", id="new"),
        pytest.param("failed", "failed", id="failed"),
        pytest.param("stale", "stale", id="stale"),
        pytest.param("all", "all", id="all"),
        pytest.param("  Stale\t", "stale", id="whitespace-and-case"),
        pytest.param("ALL", "all", id="upper-case"),
    ],
)
def test_maintenance_mode_is_trimmed_and_lower_cased(raw_value, expected):
    assert _parse_maintenance_mode(raw_value) == expected
    assert _parse_maintenance_mode(raw_value, allow_balanced=True) == expected


@pytest.mark.parametrize("raw_value", ["balanced", " Balanced "])
def test_balanced_mode_is_accepted_only_where_it_is_allowed(raw_value):
    assert _parse_maintenance_mode(raw_value, allow_balanced=True) == "balanced"

    with pytest.raises(ValueError) as excinfo:
        _parse_maintenance_mode(raw_value)

    _assert_value_error(excinfo, _MAINTENANCE_MODES)


@pytest.mark.parametrize(
    "raw_value",
    [
        pytest.param(None, id="none"),
        pytest.param("", id="empty"),
        pytest.param("   ", id="blank"),
        pytest.param("bogus", id="unknown"),
        pytest.param("new,stale", id="two-modes"),
        pytest.param("new stale", id="two-words"),
        pytest.param("new-", id="mode-with-a-suffix"),
    ],
)
def test_unknown_maintenance_mode_lists_the_accepted_modes(raw_value):
    with pytest.raises(ValueError) as excinfo:
        _parse_maintenance_mode(raw_value)
    _assert_value_error(excinfo, _MAINTENANCE_MODES)

    with pytest.raises(ValueError) as excinfo:
        _parse_maintenance_mode(raw_value, allow_balanced=True)
    _assert_value_error(excinfo, _BALANCED_MODES)


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        pytest.param("new", "new", id="new"),
        pytest.param("failed", "failed", id="failed"),
        pytest.param("all", "all", id="all"),
        pytest.param("  Failed\n", "failed", id="whitespace-and-case"),
    ],
)
def test_download_mode_is_trimmed_and_lower_cased(raw_value, expected):
    assert _parse_download_mode(raw_value) == expected


@pytest.mark.parametrize(
    "raw_value",
    [
        pytest.param(None, id="none"),
        pytest.param("", id="empty"),
        pytest.param("   ", id="blank"),
        pytest.param("stale", id="stale"),
        pytest.param("balanced", id="balanced"),
        pytest.param("bogus", id="unknown"),
        pytest.param("new,all", id="two-modes"),
    ],
)
def test_download_mode_accepts_only_new_failed_and_all(raw_value):
    with pytest.raises(ValueError) as excinfo:
        _parse_download_mode(raw_value)

    _assert_value_error(excinfo, _DOWNLOAD_MODES)


@pytest.mark.parametrize(
    ("task", "body_kwargs", "message"),
    [
        pytest.param(
            verification.verify, {"mode": "bogus"}, _BALANCED_MODES, id="asset-verification"
        ),
        pytest.param(link.check_sites, {"mode": "bogus"}, _BALANCED_MODES, id="link-site"),
        pytest.param(
            link.sync_screenshots, {"mode": "bogus"}, _BALANCED_MODES, id="link-screenshot"
        ),
        pytest.param(
            youtube.sync_thumbnails,
            {"mode": "bogus"},
            _BALANCED_MODES,
            id="youtube-thumbnail",
        ),
        pytest.param(
            youtube.download, {"mode": "stale"}, _DOWNLOAD_MODES, id="youtube-download-stale"
        ),
        pytest.param(
            youtube.download,
            {"mode": "balanced"},
            _DOWNLOAD_MODES,
            id="youtube-download-balanced",
        ),
    ],
)
def test_tasks_list_their_accepted_modes_for_an_invalid_mode(
    no_executor_runs, task, body_kwargs, message
):
    with pytest.raises(ValueError) as excinfo:
        invoke_task(task, body_kwargs)

    _assert_value_error(excinfo, message)


# --- kind --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        pytest.param(None, None, id="none"),
        pytest.param("", None, id="empty"),
        pytest.param("  \t", None, id="blank"),
        pytest.param(",", None, id="only-a-comma"),
        pytest.param(" , , ", None, id="only-blank-items"),
        pytest.param("verification", (RetryableKind.VERIFICATION,), id="one-kind"),
        pytest.param(
            " youtube_download ,\tverification\n",
            (RetryableKind.YOUTUBE_DOWNLOAD, RetryableKind.VERIFICATION),
            id="whitespace-around-items-and-order-kept",
        ),
        pytest.param(
            "verification,,link_site_check,",
            (RetryableKind.VERIFICATION, RetryableKind.LINK_SITE_CHECK),
            id="empty-items-are-skipped",
        ),
        pytest.param(
            "link_site_check,verification,link_site_check,verification",
            (RetryableKind.LINK_SITE_CHECK, RetryableKind.VERIFICATION),
            id="duplicates-are-dropped-and-first-position-kept",
        ),
        pytest.param(
            "verification,link_site_check,link_screenshot_sync,"
            "youtube_thumbnail_sync,youtube_download",
            tuple(RetryableKind),
            id="every-kind",
        ),
    ],
)
def test_retry_kind_filter_is_a_comma_separated_list_of_kinds(raw_value, expected):
    assert _parse_retryable_kinds(raw_value) == expected


@pytest.mark.parametrize(
    "raw_value",
    [
        pytest.param("bogus", id="unknown"),
        pytest.param("verification,bogus", id="unknown-after-a-valid-kind"),
        pytest.param("Verification", id="upper-case"),
        pytest.param("link-site-check", id="dashes-instead-of-underscores"),
        pytest.param("verification link_site_check", id="space-separated"),
    ],
)
def test_unknown_retry_kind_lists_the_accepted_kinds(raw_value):
    with pytest.raises(ValueError) as excinfo:
        _parse_retryable_kinds(raw_value)

    _assert_value_error(excinfo, _KINDS)


# --- interactive restore selection -------------------------------------------

_DELETED_ASSETS = [
    {"id": 10, "title": "first", "type": "link", "deleted_at": "2026-03-14T00:00:00"},
    {"id": 11, "title": "second", "type": "image", "deleted_at": "2026-03-14T01:00:00"},
    {"id": 12, "title": "third", "type": "audio", "deleted_at": ""},
]
_LISTING = (
    "Soft-deleted assets:\n"
    "1. id=10 type=link title=first deleted_at=2026-03-14T00:00:00\n"
    "2. id=11 type=image title=second deleted_at=2026-03-14T01:00:00\n"
    "3. id=12 type=audio title=third deleted_at=\n"
)
_INVALID_SELECTION = "Invalid selection. Enter list numbers like 1 or 1,3.\n"
_PROMPT = "Select asset numbers to restore (comma-separated, blank to cancel): "


def _select_with_answers(monkeypatch, answers):
    remaining = list(answers)
    prompts = []

    def fake_input(prompt):
        prompts.append(prompt)
        return remaining.pop(0)

    monkeypatch.setattr(lifecycle, "_list_deleted_assets", lambda: _DELETED_ASSETS)
    monkeypatch.setattr("builtins.input", fake_input)

    selected = lifecycle._select_deleted_asset_ids()

    assert remaining == []
    assert prompts == [_PROMPT] * len(answers)
    return selected


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        pytest.param("2", [11], id="one-number"),
        pytest.param("3,1", [12, 10], id="order-of-the-answer-is-kept"),
        pytest.param(" 1 ,\t2 ", [10, 11], id="whitespace-around-items"),
        pytest.param("1,,3,", [10, 12], id="empty-items-are-skipped"),
        pytest.param("2,1,2,1", [11, 10], id="duplicates-are-dropped"),
        pytest.param("03", [12], id="leading-zero"),
        pytest.param(",", [], id="only-a-comma-selects-nothing"),
    ],
)
def test_restore_selection_maps_list_numbers_to_asset_ids(
    monkeypatch, capsys, answer, expected
):
    assert _select_with_answers(monkeypatch, [answer]) == expected
    assert capsys.readouterr().out == _LISTING


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param("", id="empty"),
        pytest.param("   ", id="blank"),
    ],
)
def test_blank_restore_selection_cancels(monkeypatch, capsys, answer):
    assert _select_with_answers(monkeypatch, [answer]) == []
    assert capsys.readouterr().out == _LISTING + "Restore cancelled.\n"


@pytest.mark.parametrize(
    "invalid_answer",
    [
        pytest.param("0", id="zero"),
        pytest.param("-1", id="negative"),
        pytest.param("4", id="past-the-end-of-the-list"),
        pytest.param("1,4", id="past-the-end-after-a-valid-number"),
        pytest.param("a", id="word"),
        pytest.param("1,x", id="word-after-a-valid-number"),
        pytest.param("1.5", id="decimal"),
        pytest.param("1 2", id="space-separated"),
    ],
)
def test_invalid_restore_selection_is_asked_again(
    monkeypatch, capsys, invalid_answer
):
    assert _select_with_answers(monkeypatch, [invalid_answer, "x", "2"]) == [11]
    assert capsys.readouterr().out == _LISTING + _INVALID_SELECTION * 2
