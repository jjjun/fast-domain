from __future__ import annotations

import pytest

from fast_domain.scripts import _asset_e2e_client
from fast_domain.scripts._asset_e2e_client import CheckFailure, parse_json_stdout


def test_parse_json_stdout_reads_last_non_empty_json_line() -> None:
    assert parse_json_stdout('noise\n{"purged_count": 1}\n') == {
        "purged_count": 1
    }


def test_verify_purge_result_accepts_target_file_deleted() -> None:
    _asset_e2e_client.verify_purge_result(
        {
            "retention_days": 0,
            "results": [
                {
                    "asset_id": 10,
                    "status": "purged",
                    "file_deleted": True,
                }
            ],
        },
        asset_id=10,
    )


def test_verify_purge_result_rejects_missing_file_delete() -> None:
    with pytest.raises(CheckFailure, match="file_deleted=true"):
        _asset_e2e_client.verify_purge_result(
            {
                "retention_days": 0,
                "results": [
                    {
                        "asset_id": 10,
                        "status": "purged",
                        "file_deleted": False,
                    }
                ],
            },
            asset_id=10,
        )


def test_cleanup_asset_still_requires_file_deleted_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        _asset_e2e_client, "soft_delete_asset", lambda client, *, asset_id: None
    )
    monkeypatch.setattr(
        _asset_e2e_client,
        "purge_asset",
        lambda client, *, asset_id: {
            "retention_days": 0,
            "results": [
                {"asset_id": asset_id, "status": "purged", "file_deleted": False}
            ],
        },
    )

    with pytest.raises(CheckFailure, match="file_deleted=true"):
        _asset_e2e_client.cleanup_asset(
            object(),
            asset_id=10,
            soft_deleted=False,
            purge=True,
            keep_on_failure=False,
        )
