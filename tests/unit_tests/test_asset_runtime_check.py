from __future__ import annotations

from fast_domain.assets.models.asset_item import AssetType


def test_parse_asset_ids_accepts_csv() -> None:
    from fast_domain.scripts.asset_runtime_check import _parse_asset_ids

    assert _parse_asset_ids("1, 2,3") == [1, 2, 3]
    assert _parse_asset_ids("") == []


def test_parse_asset_ids_rejects_non_positive() -> None:
    from fast_domain.scripts.asset_runtime_check import _parse_asset_ids

    try:
        _parse_asset_ids("0")
    except ValueError as exc:
        assert "positive integers" in str(exc)
    else:
        raise AssertionError("Expected ValueError")


def test_print_runtime_info_shows_ffprobe_resolution(monkeypatch, capsys):
    from fast_domain.scripts import asset_runtime_check

    monkeypatch.setattr(asset_runtime_check.shutil, "which", lambda _binary: "C:/ffprobe.exe")

    asset_runtime_check.print_runtime_info()
    out = capsys.readouterr().out

    assert "[Asset Runtime]" in out
    assert "ffprobe_resolved    : C:/ffprobe.exe" in out


def test_collect_assets_filters_non_file_backed(monkeypatch):
    from types import SimpleNamespace

    from fast_domain.scripts import asset_runtime_check

    class FakeQuery:
        def order_by(self, *_args, **_kwargs):
            return self

        def filter(self, *_args, **_kwargs):
            return self

        def all(self):
            return [
                SimpleNamespace(
                    id=1,
                    type=AssetType.IMAGE,
                    title="thumb",
                    storage_path="assets/general/thumb.jpg",
                    deleted_at=None,
                    verification_status=SimpleNamespace(value="not_required"),
                ),
                SimpleNamespace(
                    id=2,
                    type=AssetType.LINK,
                    title="link",
                    storage_path="",
                    deleted_at=None,
                    verification_status=SimpleNamespace(value="not_required"),
                ),
            ]

    class FakeSession:
        def query(self, *_args, **_kwargs):
            return FakeQuery()

    class FakeTransaction:
        def __enter__(self):
            return FakeSession()

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(
        asset_runtime_check,
        "get_reusable_sync_transaction",
        lambda: FakeTransaction(),
    )

    rows = asset_runtime_check._collect_assets(include_deleted=False, only_file_backed=True)

    assert len(rows) == 1
    assert rows[0].asset_id == 1
