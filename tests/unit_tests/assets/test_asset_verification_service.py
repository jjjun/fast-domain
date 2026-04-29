from unittest.mock import MagicMock

from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationResult,
    AssetVerificationService,
)


def test_verify_assets_balanced_uses_balanced_mixin_with_source(monkeypatch):
    service = AssetVerificationService(session=MagicMock())
    candidate_calls = []
    verified_calls = []

    def fake_list_candidate_ids(*, mode, limit, **kwargs):
        candidate_calls.append((mode, limit, kwargs))
        return [1, 2] if mode == "new" else [3, 4]

    def fake_verify_asset(asset_id, *, source="manual"):
        verified_calls.append((asset_id, source))
        return AssetVerificationResult(
            asset_id=asset_id,
            status="verified",
            source=source,
            updated_fields=[],
            verified_metadata={},
            diff_metadata={},
        )

    monkeypatch.setattr(service, "list_candidate_ids", fake_list_candidate_ids)
    monkeypatch.setattr(service, "verify_asset", fake_verify_asset)

    results = service.verify_assets_balanced(limit=4, source="unit")

    assert candidate_calls == [("new", 2, {}), ("stale", 2, {})]
    assert verified_calls == [(1, "unit"), (2, "unit"), (3, "unit"), (4, "unit")]
    assert [result.asset_id for result in results] == [1, 2, 3, 4]
