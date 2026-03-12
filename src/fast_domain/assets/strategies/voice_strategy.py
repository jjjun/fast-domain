"""Voice asset type strategy."""

from typing import Any, Dict, Optional

from fast_domain.assets.strategies.base import AssetTypeStrategy


class VoiceStrategy(AssetTypeStrategy):
    """Voice type specific logic for update-only generic flows."""

    async def create_asset(
        self,
        service: Any,
        title: str,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params,
    ):
        """Voice asset creation is intentionally not part of generic asset create."""
        raise NotImplementedError(
            "Voice asset creation is not part of generic asset create. "
            "Register a project-specific voice asset creation workflow instead."
        )

    def validate_create(self, data: Dict[str, Any]) -> None:
        if "duration_ms" in data and data["duration_ms"] < 0:
            raise ValueError("duration_ms must be non-negative")

    def validate_update(self, data: Dict[str, Any]) -> None:
        if (
            "duration_ms" in data
            and data["duration_ms"] is not None
            and data["duration_ms"] < 0
        ):
            raise ValueError("duration_ms must be non-negative")

    def apply_update(self, asset_item, update_data: Dict[str, Any]) -> None:
        if not asset_item.voice:
            return

        field_mapping = {
            "actor_name": "actor_name",
            "character_name": "character_name",
            "text": "text",
            "duration_ms": "duration_ms",
        }

        for field, attr in field_mapping.items():
            if field in update_data and update_data[field] is not None:
                setattr(asset_item.voice, attr, update_data[field])
