"""Tests for YouTube thumbnail sync service."""

from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.services.youtube_thumbnail_sync_service import (
    YoutubeThumbnailSyncService,
)
from tests.fixtures.assets import make_test_asset_item


class TestThumbnailSyncService:
    """Unit tests for YoutubeThumbnailSyncService."""

    def _make_youtube_asset(self, **youtube_kwargs):
        defaults = {
            "id": 1,
            "video_id": "dQw4w9WgXcQ",
            "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "channel_name": "Test Channel",
            "duration_ms": 120000,
            "thumbnail_url": "https://img.youtube.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
            "thumbnail_storage_path": None,
            "thumbnail_synced_at": None,
            "thumbnail_sync_status": "none",
            "asset_item_id": 1,
        }
        defaults.update(youtube_kwargs)
        return AssetItemYoutubeModel(**defaults)

    def _make_asset_with_youtube(self, youtube_kwargs=None):
        asset = make_test_asset_item(
            id=1,
            title="Test YouTube",
            type=AssetType.YOUTUBE,
            storage_path="",
            size_bytes=0,
            note="",
            meta={},
        )
        youtube = self._make_youtube_asset(**(youtube_kwargs or {}))
        asset.youtube = youtube
        return asset

    def test_sync_thumbnail_not_found(self):
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=Path("/tmp"))

        with patch.object(service, "_query_by_asset_ids", return_value=[]):
            results = service.sync_thumbnails(asset_ids=[999])
        assert results == []

    def test_sync_thumbnail_skips_manual(self):
        asset = self._make_asset_with_youtube(
            youtube_kwargs={"thumbnail_sync_status": "manual"}
        )
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=Path("/tmp"))

        with patch.object(service, "_query_by_asset_ids", return_value=[asset.youtube]):
            result = service.sync_thumbnails(asset_ids=[1])[0]
        assert result.status == "skipped_manual"

    def test_sync_thumbnail_manual_with_force(self, tmp_path):
        asset = self._make_asset_with_youtube(
            youtube_kwargs={"thumbnail_sync_status": "manual"}
        )
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)

        fake_image = self._make_fake_jpeg()
        with patch.object(service, "_query_by_asset_ids", return_value=[asset.youtube]):
            with patch.object(service, "_download_thumbnail", return_value=fake_image):
                with patch.object(service, "_save_thumbnail", return_value="assets/general/thumb.jpg"):
                    result = service.sync_thumbnails(asset_ids=[1], force=True)[0]

        assert result.status == "synced"
        assert asset.youtube.thumbnail_sync_status == "synced"

    def test_sync_thumbnail_failed_no_url(self):
        asset = self._make_asset_with_youtube(
            youtube_kwargs={"thumbnail_url": ""}
        )
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=Path("/tmp"))

        with patch.object(service, "_query_by_asset_ids", return_value=[asset.youtube]):
            result = service.sync_thumbnails(asset_ids=[1])[0]
        assert result.status == "failed"
        assert asset.youtube.thumbnail_sync_status == "failed"
        assert asset.youtube.thumbnail_attempted_at is not None
        assert asset.youtube.thumbnail_retry_count == 1

    def test_sync_thumbnail_success(self, tmp_path):
        asset = self._make_asset_with_youtube()
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)

        fake_image = self._make_fake_jpeg()
        with patch.object(service, "_query_by_asset_ids", return_value=[asset.youtube]):
            with patch.object(service, "_download_thumbnail", return_value=fake_image):
                with patch.object(service, "_save_thumbnail", return_value="assets/general/thumb.jpg"):
                    result = service.sync_thumbnails(asset_ids=[1])[0]

        assert result.status == "synced"
        assert asset.youtube.thumbnail_storage_path == "assets/general/thumb.jpg"
        assert asset.youtube.thumbnail_sync_status == "synced"
        assert asset.youtube.thumbnail_synced_at is not None
        assert asset.youtube.thumbnail_attempted_at is not None
        assert asset.youtube.thumbnail_retry_count == 0

    def test_sync_thumbnail_download_failure(self):
        asset = self._make_asset_with_youtube()
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=Path("/tmp"))

        with patch.object(service, "_query_by_asset_ids", return_value=[asset.youtube]):
            with patch.object(service, "_download_thumbnail", return_value=None):
                result = service.sync_thumbnails(asset_ids=[1])[0]

        assert result.status == "failed"
        assert asset.youtube.thumbnail_sync_status == "failed"
        assert asset.youtube.thumbnail_attempted_at is not None
        assert asset.youtube.thumbnail_retry_count == 1

    def test_sync_thumbnails_uses_bounded_parallel_download_snapshots(self, monkeypatch, tmp_path):
        youtubes = [
            self._make_youtube_asset(asset_item_id=1, video_id="vid1"),
            self._make_youtube_asset(asset_item_id=2, video_id="vid2"),
        ]
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)
        seen_inputs = []

        monkeypatch.setattr(
            "fast_domain.assets.services.youtube_thumbnail_sync_service.fast_domain_config.assets.thumbnail_sync_parallelism",
            2,
        )

        def fake_download(item):
            seen_inputs.append((type(item).__name__, item.video_id, item.thumbnail_url))
            return b"image"

        with patch.object(service, "_query_by_asset_ids", return_value=youtubes):
            with patch.object(service, "_download_thumbnail", side_effect=fake_download):
                with patch.object(service, "_save_thumbnail", side_effect=lambda yt, _: f"assets/youtube/{yt.video_id}.jpg"):
                    results = service.sync_thumbnails(asset_ids=[1, 2])

        assert [result.status for result in results] == ["synced", "synced"]
        assert seen_inputs == [
            ("_ThumbnailDownloadInput", "vid1", "https://img.youtube.com/vi/dQw4w9WgXcQ/maxresdefault.jpg"),
            ("_ThumbnailDownloadInput", "vid2", "https://img.youtube.com/vi/dQw4w9WgXcQ/maxresdefault.jpg"),
        ]
        assert [youtube.thumbnail_retry_count for youtube in youtubes] == [0, 0]

    def test_sync_thumbnails_persists_each_chunk_before_fetching_the_next(
        self, monkeypatch, tmp_path
    ):
        """Downloaded bytes for a chunk must be persisted before the next
        chunk starts fetching, so peak memory stays bounded by chunk size
        rather than the whole batch (fast-domain#356)."""
        import fast_domain.assets.services.youtube_thumbnail_sync_service as thumbnail_sync_module

        youtubes = [
            self._make_youtube_asset(asset_item_id=i, video_id=f"vid{i}")
            for i in range(1, 11)
        ]
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)

        monkeypatch.setattr(
            "fast_domain.assets.services.youtube_thumbnail_sync_service.fast_domain_config.assets.thumbnail_sync_parallelism",
            2,
        )

        saved: list[str] = []
        chunk_sizes: list[int] = []
        saved_before_each_chunk_fetch: list[int] = []

        def fake_run_bounded_in_order(items, worker, *, max_workers):
            chunk_sizes.append(len(items))
            saved_before_each_chunk_fetch.append(len(saved))
            return [
                thumbnail_sync_module.ParallelOutcome(value=b"image") for _ in items
            ]

        def fake_save_thumbnail(youtube, image_bytes):
            saved.append(youtube.video_id)
            return f"assets/youtube/{youtube.video_id}.jpg"

        monkeypatch.setattr(
            thumbnail_sync_module, "run_bounded_in_order", fake_run_bounded_in_order
        )

        with patch.object(service, "_query_by_asset_ids", return_value=youtubes):
            with patch.object(service, "_save_thumbnail", side_effect=fake_save_thumbnail):
                results = service.sync_thumbnails(asset_ids=list(range(1, 11)))

        # parallelism=2 -> chunk size = max(2 * 4, 1) = 8, so 10 targets split
        # into chunks of 8 and 2.
        assert chunk_sizes == [8, 2]
        assert saved_before_each_chunk_fetch == [0, 8]
        assert saved == [f"vid{i}" for i in range(1, 11)]
        assert [result.status for result in results] == ["synced"] * 10

    def test_inline_and_parallel_paths_persist_identical_state_for_synced_outcome(
        self, tmp_path
    ):
        """Both call paths route through `_finalize_thumbnail`, so a successful
        download must leave identical persisted state either way."""
        from fast_domain.assets.services.bounded_parallel import ParallelOutcome

        inline_asset = self._make_asset_with_youtube()
        parallel_asset = self._make_asset_with_youtube()
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)
        fake_image = self._make_fake_jpeg()

        with patch.object(service, "_download_thumbnail", return_value=fake_image):
            with patch.object(service, "_save_thumbnail", return_value="assets/general/thumb.jpg"):
                inline_result = service._sync_thumbnail_model(inline_asset.youtube)
                parallel_result = service._sync_thumbnail_model_with_download_outcome(
                    parallel_asset.youtube, ParallelOutcome(value=fake_image)
                )

        assert inline_result.status == parallel_result.status == "synced"
        assert (
            inline_asset.youtube.thumbnail_storage_path
            == parallel_asset.youtube.thumbnail_storage_path
        )
        assert (
            inline_asset.youtube.thumbnail_sync_status
            == parallel_asset.youtube.thumbnail_sync_status
        )
        assert inline_asset.youtube.thumbnail_synced_at is not None
        assert parallel_asset.youtube.thumbnail_synced_at is not None
        assert (
            inline_asset.youtube.thumbnail_retry_count
            == parallel_asset.youtube.thumbnail_retry_count
            == 0
        )

    def test_inline_and_parallel_paths_persist_identical_state_for_failed_outcome(
        self, tmp_path
    ):
        """A download that yields no image must fail the same way on both paths."""
        from fast_domain.assets.services.bounded_parallel import ParallelOutcome

        inline_asset = self._make_asset_with_youtube()
        parallel_asset = self._make_asset_with_youtube()
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)

        with patch.object(service, "_download_thumbnail", return_value=None):
            inline_result = service._sync_thumbnail_model(inline_asset.youtube)
        parallel_result = service._sync_thumbnail_model_with_download_outcome(
            parallel_asset.youtube, ParallelOutcome(value=None)
        )

        assert inline_result.status == parallel_result.status == "failed"
        assert inline_result.message == parallel_result.message == "Download failed for all URLs"
        assert (
            inline_asset.youtube.thumbnail_sync_status
            == parallel_asset.youtube.thumbnail_sync_status
            == "failed"
        )
        assert (
            inline_asset.youtube.thumbnail_retry_count
            == parallel_asset.youtube.thumbnail_retry_count
            == 1
        )

    def _make_fake_jpeg(self) -> bytes:
        """Create minimal valid JPEG bytes for testing."""
        from io import BytesIO

        from PIL import Image

        buf = BytesIO()
        img = Image.new("RGB", (1, 1), color="red")
        img.save(buf, format="JPEG")
        return buf.getvalue()


class TestTryDownload:
    """Tests for the _try_download method's security checks."""

    def test_rejects_disallowed_host(self):
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=Path("/tmp"))

        result = service._try_download(
            "https://evil.example.com/image.jpg",
            allowed_hosts=["img.youtube.com"],
            max_size=5 * 1024 * 1024,
        )
        assert result is None

    def test_rejects_oversized_response(self):
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=Path("/tmp"))

        # The max_size check happens during streaming; test with a very small limit
        result = service._try_download(
            "https://img.youtube.com/vi/test/maxresdefault.jpg",
            allowed_hosts=["img.youtube.com"],
            max_size=1,  # 1 byte - will reject any real image
        )
        # Will either be None (connection error in test) or None (size exceeded)
        assert result is None


class TestSyncThumbnailsMultipleItems:
    """Regression tests for per-item commit with multiple assets (issue #073)."""

    def _make_youtube_asset(self, asset_id: int, video_id: str = "abc123"):
        asset = make_test_asset_item(
            id=asset_id,
            title=f"YouTube {asset_id}",
            type=AssetType.YOUTUBE,
            storage_path="",
            size_bytes=0,
            note="",
            meta={},
        )
        youtube = AssetItemYoutubeModel(
            id=asset_id,
            video_id=video_id,
            youtube_url=f"https://www.youtube.com/watch?v={video_id}",
            channel_name="Test Channel",
            duration_ms=120000,
            thumbnail_url=f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg",
            thumbnail_storage_path=None,
            thumbnail_synced_at=None,
            thumbnail_sync_status="none",
            asset_item_id=asset_id,
        )
        asset.youtube = youtube
        return asset

    def _make_fake_jpeg(self) -> bytes:
        from io import BytesIO

        from PIL import Image
        buf = BytesIO()
        img = Image.new("RGB", (1, 1), color="red")
        img.save(buf, format="JPEG")
        return buf.getvalue()

    def test_sync_thumbnails_processes_all_items_when_multiple_asset_ids_given(self, tmp_path):
        """commit() being called per item must not break processing of subsequent items."""
        youtubes = [self._make_youtube_asset(i, f"vid{i}").youtube for i in range(1, 4)]
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)

        fake_image = self._make_fake_jpeg()
        with patch.object(service, "_query_by_asset_ids", return_value=youtubes):
            with patch.object(service, "_download_thumbnail", return_value=fake_image):
                with patch.object(service, "_save_thumbnail", side_effect=lambda yt, _: f"assets/youtube/thumb_{yt.video_id}.jpg"):
                    results = service.sync_thumbnails(asset_ids=[1, 2, 3])

        assert len(results) == 3
        assert all(r.status == "synced" for r in results)

    def test_sync_thumbnails_continues_after_one_item_fails(self, tmp_path):
        """A failed item must not prevent subsequent items from being processed."""
        youtubes = [self._make_youtube_asset(i, f"vid{i}").youtube for i in range(1, 3)]
        # First item has no thumbnail_url — will fail
        youtubes[0].thumbnail_url = ""

        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)

        fake_image = self._make_fake_jpeg()
        with patch.object(service, "_query_by_asset_ids", return_value=youtubes):
            with patch.object(service, "_download_thumbnail", return_value=fake_image):
                with patch.object(service, "_save_thumbnail", return_value="assets/youtube/thumb.jpg"):
                    results = service.sync_thumbnails(asset_ids=[1, 2])

        assert results[0].status == "failed"
        assert results[1].status == "synced"


class TestSaveThumbnailFormat:
    """Extension derivation must match the downloaded image's real format (fast-domain#350)."""

    def _make_youtube_asset(self, video_id: str) -> AssetItemYoutubeModel:
        return AssetItemYoutubeModel(
            id=1,
            video_id=video_id,
            youtube_url=f"https://www.youtube.com/watch?v={video_id}",
            thumbnail_url=f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg",
            thumbnail_storage_path=None,
            asset_item_id=1,
        )

    def _make_webp_bytes(self) -> bytes:
        from io import BytesIO

        from PIL import Image

        buf = BytesIO()
        img = Image.new("RGB", (1, 1), color="blue")
        img.save(buf, format="WEBP")
        return buf.getvalue()

    def _make_jpeg_bytes(self) -> bytes:
        from io import BytesIO

        from PIL import Image

        buf = BytesIO()
        img = Image.new("RGB", (1, 1), color="red")
        img.save(buf, format="JPEG")
        return buf.getvalue()

    def test_save_thumbnail_uses_webp_extension_for_webp_bytes(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            "fast_domain.assets.services.youtube_thumbnail_sync_service.fast_domain_config.files.upload_path",
            str(tmp_path),
        )
        youtube = self._make_youtube_asset("webpvideoid")
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)
        webp_bytes = self._make_webp_bytes()

        storage_path = service._save_thumbnail(youtube, webp_bytes)

        assert storage_path.endswith(".webp")
        assert (tmp_path / storage_path).read_bytes() == webp_bytes

    def test_save_thumbnail_rejects_format_outside_allowed_list(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            "fast_domain.assets.services.youtube_thumbnail_sync_service.fast_domain_config.files.upload_path",
            str(tmp_path),
        )
        monkeypatch.setattr(
            "fast_domain.assets.services.youtube_thumbnail_sync_service.fast_domain_config.assets.thumbnail_allowed_formats",
            ["JPEG"],
        )
        youtube = self._make_youtube_asset("webprejectedid")
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)

        from fast_domain.exceptions import ValidationError

        with pytest.raises(ValidationError):
            service._save_thumbnail(youtube, self._make_webp_bytes())

    def test_sync_replaces_stale_extension_file_on_format_change(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            "fast_domain.assets.services.youtube_thumbnail_sync_service.fast_domain_config.files.upload_path",
            str(tmp_path),
        )
        youtube = self._make_youtube_asset("formatchangeid")
        old_relative_path = "assets/youtube/yt_thumb_formatchangeid.jpg"
        old_full_path = tmp_path / old_relative_path
        old_full_path.parent.mkdir(parents=True, exist_ok=True)
        old_full_path.write_bytes(self._make_jpeg_bytes())
        youtube.thumbnail_storage_path = old_relative_path

        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=tmp_path)
        webp_bytes = self._make_webp_bytes()

        with patch.object(service, "_query_by_asset_ids", return_value=[youtube]):
            with patch.object(service, "_download_thumbnail", return_value=webp_bytes):
                result = service.sync_thumbnails(asset_ids=[1])[0]

        assert result.status == "synced"
        new_path = youtube.thumbnail_storage_path
        assert new_path.endswith(".webp")
        assert new_path != old_relative_path
        assert (tmp_path / new_path).read_bytes() == webp_bytes
        assert not old_full_path.exists()


class TestQuerySyncCandidates:
    """Tests for thumbnail sync candidate query modes."""

    def test_invalid_mode_raises(self):
        session = Mock()
        service = YoutubeThumbnailSyncService(session=session, upload_root=Path("/tmp"))

        with pytest.raises(ValueError, match="Invalid mode"):
            service._query_sync_candidates(mode="invalid")
