"""Asset type strategy base class"""
from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel


class AssetTypeStrategy(ABC):
    """Asset type specific logic encapsulation

    各 asset type の固有ロジックを実装するための基底クラス。
    Strategy Pattern を使用して、type ごとの処理を分離します。
    """

    @abstractmethod
    async def create_asset(
        self,
        service: Any,  # AssetItemService
        title: Optional[str] = None,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params
    ) -> "AssetItemModel":
        """Type固有のアセット作成処理

        Args:
            service: AssetItemService インスタンス
            title: アセットタイトル
            note: メモ
            metadata: メタデータ辞書
            **type_specific_params: Type固有のパラメータ
                - audio: file, duration_ms
                - video: file, width, height, fps, duration_ms, codec
                - youtube: youtube_url

        Returns:
            作成された AssetItemModel

        Raises:
            ValidationError: バリデーションエラー
            DuplicateResourceError: タイトル重複
            ServiceError: その他のエラー
        """
        pass

    @abstractmethod
    def validate_create(self, data: Dict[str, Any]) -> None:
        """作成時のバリデーション

        Args:
            data: 作成リクエストデータ

        Raises:
            ValidationError: バリデーションエラー
        """
        pass

    @abstractmethod
    def validate_update(self, data: Dict[str, Any]) -> None:
        """更新時のバリデーション

        Args:
            data: 更新リクエストデータ

        Raises:
            ValidationError: バリデーションエラー
        """
        pass

    @abstractmethod
    def apply_update(self, asset_item, update_data: Dict[str, Any]) -> None:
        """更新データを asset item に適用

        Args:
            asset_item: AssetItemModel インスタンス
            update_data: 更新データ辞書
        """
        pass

    def fetch_metadata(self, **kwargs) -> Optional[Dict[str, Any]]:
        """外部APIからメタデータを取得（オプション）

        Args:
            **kwargs: type 固有のパラメータ

        Returns:
            メタデータ辞書、または None
        """
        return None

    async def fetch_metadata_async(self, **kwargs) -> Optional[Dict[str, Any]]:
        return self.fetch_metadata(**kwargs)
