from __future__ import annotations

import json
import logging
import subprocess
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from typing import Any

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVerificationStatus,
)
from fast_domain.assets.models.asset_item_verification_log import (
    AssetItemVerificationLogModel,
)
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services._balanced_batch_mixin import BalancedBatchMixin
from fast_domain.assets.services.retry_policy import (
    apply_failed_retry_filters,
    build_failed_retry_policy,
    mark_retry_failure,
    mark_retry_success,
)
from fast_domain.assets.services.retryable_kinds import RETRYABLE_KINDS, RetryableKind
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.subprocess_env import build_subprocess_env
from fast_domain.exceptions import ResourceNotFoundError, ValidationError

_FFPROBE_TIMEOUT_SECONDS = 30
_FFPROBE_STDOUT_MAX_BYTES = 4 * 1024 * 1024
_FFPROBE_STDERR_MAX_BYTES = 4096
_FFPROBE_READ_CHUNK_BYTES = 64 * 1024
# The width, height, fps and duration_ms columns are 32-bit INTEGER.
_INT32_MAX = 2**31 - 1

_VERIFIABLE_FIELDS: dict[AssetType, list[str]] = {
    AssetType.AUDIO: ["duration_ms"],
    AssetType.VIDEO: ["width", "height", "fps", "duration_ms", "codec"],
}

logger = logging.getLogger(__name__)


def _read_limited_subprocess_output(
    stream,
    sink: bytearray,
    limit: int,
    exceeded: threading.Event | None,
) -> None:
    while chunk := stream.read(_FFPROBE_READ_CHUNK_BYTES):
        remaining = limit - len(sink)
        if len(chunk) > remaining and exceeded is not None:
            exceeded.set()
        if remaining > 0:
            sink.extend(chunk[:remaining])


def _require_int32_range(name: str, value: float) -> float:
    """Reject values an INTEGER column cannot hold before they reach the ORM."""
    # NaN fails both comparisons, so it is rejected together with inf and negatives.
    if not 0 <= value <= _INT32_MAX:
        raise ValidationError(f"ffprobe {name} is out of range")
    return value


@dataclass
class AssetVerificationResult:
    asset_id: int
    status: str
    source: str
    updated_fields: list[str]
    verified_metadata: dict[str, Any]
    diff_metadata: dict[str, Any]
    error: str = ""


class AssetVerificationService(BalancedBatchMixin[int, AssetVerificationResult]):
    """Verify file-backed asset metadata and persist normalized values."""

    SUPPORTED_TYPES = {AssetType.AUDIO, AssetType.VIDEO}
    RETRYABLE_KIND = RETRYABLE_KINDS[RetryableKind.VERIFICATION]

    def __init__(self, session, asset_repo: SyncAssetItemRepository | None = None):
        self.session = session
        self.asset_repo = asset_repo or SyncAssetItemRepository(AssetItemModel, session=session)

    def verify_asset(self, asset_id: int, *, source: str = "manual") -> AssetVerificationResult:
        asset = self.asset_repo.get_by_id(
            asset_id,
            include_deleted=True,
            options=SyncAssetItemRepository.detail_load_options(include_tags=False),
        )
        if not asset:
            raise ResourceNotFoundError(f"Asset item {asset_id} not found")

        if asset.type not in self.SUPPORTED_TYPES:
            return AssetVerificationResult(
                asset_id=asset_id,
                status="skipped_not_supported",
                source=source,
                updated_fields=[],
                verified_metadata={},
                diff_metadata={},
            )

        try:
            verified_metadata = self._verify_metadata(asset)
            client_metadata = self._build_client_metadata(asset)
            diff_metadata = self._build_diff_metadata(client_metadata, verified_metadata)

            # A SAVEPOINT keeps the session usable when the flush fails (for
            # example an out-of-range value); only this asset's write is undone
            # and the failure is recorded below.
            with self.session.begin_nested():
                updated_fields = self._apply_verified_metadata(asset, verified_metadata)

                asset.verification_status = (
                    AssetVerificationStatus.MISMATCH
                    if diff_metadata
                    else AssetVerificationStatus.VERIFIED
                )
                asset.verified_at = datetime.now(timezone.utc)
                mark_retry_success(
                    asset,
                    attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
                    retry_count_column=self.RETRYABLE_KIND.retry_count_column,
                )
                asset.verification_error = ""

                self.session.add(
                    AssetItemVerificationLogModel(
                        asset_item_id=asset.id,
                        status=asset.verification_status.value,
                        source=source,
                        message=(
                            "Server-calculated metadata differs from client-provided metadata"
                            if diff_metadata
                            else "Metadata verified successfully"
                        ),
                        client_metadata=client_metadata,
                        verified_metadata=verified_metadata,
                        diff_metadata=diff_metadata,
                    )
                )
                self.session.flush()

            return AssetVerificationResult(
                asset_id=asset.id,
                status=asset.verification_status.value,
                source=source,
                updated_fields=updated_fields,
                verified_metadata=verified_metadata,
                diff_metadata=diff_metadata,
            )
        except Exception as exc:
            error = type(exc).__name__
            logger.warning(
                "Asset verification failed for asset_id=%s error_type=%s",
                asset_id,
                error,
            )
            asset.verification_status = AssetVerificationStatus.VERIFICATION_FAILED
            asset.verification_error = error
            mark_retry_failure(
                asset,
                attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
                retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            )
            self.session.add(
                AssetItemVerificationLogModel(
                    asset_item_id=asset.id,
                    status=AssetVerificationStatus.VERIFICATION_FAILED.value,
                    source=source,
                    message=error,
                    client_metadata=self._build_client_metadata(asset),
                    verified_metadata={},
                    diff_metadata={},
                )
            )
            self.session.flush()
            return AssetVerificationResult(
                asset_id=asset.id,
                status=AssetVerificationStatus.VERIFICATION_FAILED.value,
                source=source,
                updated_fields=[],
                verified_metadata={},
                diff_metadata={},
                error=error,
            )

    def verify_assets(
        self,
        *,
        asset_ids: list[int] | None = None,
        limit: int | None = None,
        mode: str = "new",
        source: str = "scheduled",
        retry_after_days: int | None = None,
        max_retries: int | None = None,
        force: bool = False,
    ) -> list[AssetVerificationResult]:
        target_ids = asset_ids or self.list_candidate_ids(
            limit=limit,
            mode=mode,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
        )
        return [self.verify_asset(asset_id, source=source) for asset_id in target_ids]

    def verify_assets_balanced(
        self,
        *,
        limit: int,
        source: str = "scheduled",
    ) -> list[AssetVerificationResult]:
        return self.process_balanced(limit=limit, source=source)

    def _list_candidates(self, mode: str, limit: int) -> list[int]:
        return self.list_candidate_ids(mode=mode, limit=limit)

    def _process_one(
        self,
        item: int,
        *,
        force: bool = False,
        source: str = "scheduled",
    ) -> AssetVerificationResult:
        return self.verify_asset(item, source=source)

    def list_candidate_ids(
        self,
        *,
        limit: int | None = None,
        mode: str = "new",
        retry_after_days: int | None = None,
        max_retries: int | None = None,
        force: bool = False,
    ) -> list[int]:
        query = self.session.query(AssetItemModel.id).filter(
            AssetItemModel.deleted_at.is_(None),
            AssetItemModel.type.in_(list(self.SUPPORTED_TYPES)),
        )

        if mode == "new":
            query = query.filter(AssetItemModel.verification_status == AssetVerificationStatus.PENDING)
        elif mode == "failed":
            query = query.filter(
                self.RETRYABLE_KIND.status_column.in_(
                    self.RETRYABLE_KIND.failed_statuses
                )
            )
            policy = build_failed_retry_policy(
                retry_after_days=retry_after_days,
                max_retries=max_retries,
                force=force,
            )
            query = apply_failed_retry_filters(
                query,
                attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
                retry_count_column=self.RETRYABLE_KIND.retry_count_column,
                disabled_at_column=self.RETRYABLE_KIND.disabled_at_column,
                policy=policy,
            )
        elif mode == "stale":
            stale_before = datetime.now(timezone.utc) - timedelta(
                hours=fast_domain_config.assets.verification_stale_after_hours
            )
            query = query.filter(
                AssetItemModel.verified_at.is_not(None),
                AssetItemModel.verified_at <= stale_before,
            )
        elif mode == "all":
            pass
        else:
            raise ValueError("mode must be one of: new, failed, stale, all")

        query = query.order_by(AssetItemModel.id.asc())
        if limit is not None:
            query = query.limit(limit)
        return [asset_id for (asset_id,) in query.all()]

    def _verify_metadata(self, asset: AssetItemModel) -> dict[str, Any]:
        file_path = self._resolve_storage_path(asset.storage_path)
        if asset.type == AssetType.AUDIO:
            verifier = fast_domain_config.assets.audio_metadata_verifier or self._verify_audio_with_ffprobe
            return verifier(file_path)
        if asset.type == AssetType.VIDEO:
            verifier = fast_domain_config.assets.video_metadata_verifier or self._verify_video_with_ffprobe
            return verifier(file_path)
        raise ValidationError(f"Unsupported asset type for verification: {asset.type.value}")

    def _verify_audio_with_ffprobe(self, file_path: Path) -> dict[str, Any]:
        payload = self._run_ffprobe(file_path)
        duration_seconds = float(payload.get("format", {}).get("duration") or 0)
        return {
            "duration_ms": int(_require_int32_range("duration_ms", duration_seconds * 1000)),
        }

    def _verify_video_with_ffprobe(self, file_path: Path) -> dict[str, Any]:
        payload = self._run_ffprobe(file_path)
        streams = payload.get("streams") or []
        video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
        duration_seconds = float(payload.get("format", {}).get("duration") or 0)
        fps = self._parse_fps(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate"))
        return {
            "width": _require_int32_range("width", int(video_stream.get("width") or 0)),
            "height": _require_int32_range("height", int(video_stream.get("height") or 0)),
            "fps": int(round(_require_int32_range("fps", fps))),
            "duration_ms": int(_require_int32_range("duration_ms", duration_seconds * 1000)),
            "codec": str(video_stream.get("codec_name") or ""),
        }

    def _run_ffprobe(self, file_path: Path) -> dict[str, Any]:
        if not file_path.exists():
            raise ValidationError("Stored file not found")

        command = [
            fast_domain_config.assets.verification_ffprobe_binary,
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(file_path),
        ]
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=build_subprocess_env(),
            )
        except FileNotFoundError as exc:
            raise ValidationError(
                f"ffprobe binary not found: {fast_domain_config.assets.verification_ffprobe_binary}"
            ) from exc

        stdout = bytearray()
        stderr = bytearray()
        stdout_exceeded = threading.Event()
        stdout_thread = threading.Thread(
            target=_read_limited_subprocess_output,
            args=(
                process.stdout,
                stdout,
                _FFPROBE_STDOUT_MAX_BYTES,
                stdout_exceeded,
            ),
            daemon=True,
        )
        stderr_thread = threading.Thread(
            target=_read_limited_subprocess_output,
            args=(process.stderr, stderr, _FFPROBE_STDERR_MAX_BYTES, None),
            daemon=True,
        )
        stdout_thread.start()
        stderr_thread.start()

        deadline = monotonic() + _FFPROBE_TIMEOUT_SECONDS
        timed_out = False
        try:
            while True:
                if stdout_exceeded.is_set():
                    break
                remaining = deadline - monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                try:
                    returncode = process.wait(timeout=min(remaining, 0.05))
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            stdout_thread.join()
            stderr_thread.join()
            process.stdout.close()
            process.stderr.close()

        if timed_out:
            raise ValidationError("ffprobe timed out")
        if stdout_exceeded.is_set():
            raise ValidationError(
                f"ffprobe stdout exceeded {_FFPROBE_STDOUT_MAX_BYTES} byte limit"
            )
        if returncode != 0:
            stderr_message = stderr.decode("utf-8", errors="replace").strip()
            first_line = stderr_message.splitlines()[0] if stderr_message else ""
            safe_line = first_line.replace(str(file_path), "[stored file]")
            resolved_path = str(file_path.resolve())
            if resolved_path != str(file_path):
                safe_line = safe_line.replace(resolved_path, "[stored file]")
            raise ValidationError(safe_line[:256] or "ffprobe failed")

        try:
            return json.loads(stdout.decode("utf-8", errors="replace") or "{}")
        except json.JSONDecodeError as exc:
            raise ValidationError("ffprobe returned invalid JSON") from exc

    @staticmethod
    def _parse_fps(value: str | None) -> float:
        if not value:
            return 0.0
        if "/" in value:
            numerator, denominator = value.split("/", 1)
            denominator_value = float(denominator or 0)
            if denominator_value == 0:
                return 0.0
            return float(numerator or 0) / denominator_value
        return float(value)

    @staticmethod
    def _resolve_storage_path(storage_path: str) -> Path:
        return fast_domain_config.files.resolve_storage_path(
            fast_domain_config.data_path,
            storage_path,
        )

    @staticmethod
    def _build_client_metadata(asset: AssetItemModel) -> dict[str, Any]:
        fields = _VERIFIABLE_FIELDS.get(asset.type)
        if not fields:
            return {}
        detail = getattr(asset, asset.type.value, None)
        if detail is None:
            return {}
        return {field: getattr(detail, field) for field in fields}

    @staticmethod
    def _build_diff_metadata(
        client_metadata: dict[str, Any],
        verified_metadata: dict[str, Any],
    ) -> dict[str, Any]:
        diff_metadata: dict[str, Any] = {}
        for key, verified_value in verified_metadata.items():
            client_value = client_metadata.get(key)
            if client_value != verified_value:
                diff_metadata[key] = {
                    "client": client_value,
                    "server": verified_value,
                }
        return diff_metadata

    @staticmethod
    def _apply_verified_metadata(asset: AssetItemModel, verified_metadata: dict[str, Any]) -> list[str]:
        fields = _VERIFIABLE_FIELDS.get(asset.type)
        if not fields:
            return []
        detail = getattr(asset, asset.type.value, None)
        if detail is None:
            return []
        updated_fields: list[str] = []
        for field in fields:
            new_value = verified_metadata.get(field, 0 if field != "codec" else "")
            if getattr(detail, field) != new_value:
                setattr(detail, field, new_value)
                updated_fields.append(field)
        return updated_fields


def serialize_verification_result(result: AssetVerificationResult) -> dict[str, Any]:
    return asdict(result)
