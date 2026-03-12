"""Link asset type strategy with URL metadata extraction"""
from datetime import datetime
from typing import Dict, Any, Optional
from urllib.parse import urlparse
import requests
from bs4 import BeautifulSoup

from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.assets.models.asset_item import AssetType, AssetItemModel
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel, VALID_LINK_TYPES
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.exceptions import ValidationError, DuplicateResourceError, ServiceError


class LinkStrategy(AssetTypeStrategy):
    """Link type specific logic with URL metadata extraction"""

    ALLOWED_UPDATE_FIELDS = {"url", "link_type", "site_name", "description", "note"}

    def __init__(self, timeout: int = 10):
        """Initialize with optional timeout

        Args:
            timeout: HTTP request timeout in seconds
        """
        self.timeout = timeout

    async def create_asset(
        self,
        service: Any,
        title: Optional[str] = None,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params
    ) -> AssetItemModel:
        """Link アセット作成

        Args:
            service: AssetItemService instance
            title: タイトル（省略時はURLから自動取得）
            note: メモ
            metadata: メタデータ
            **type_specific_params:
                - url (required): リンクURL
                - link_type (optional): リンクタイプ（デフォルト: "other"）
                - site_name (optional): サイト名（省略時は自動取得）
                - description (optional): 説明（省略時は自動取得）

        Returns:
            作成された AssetItemModel

        Raises:
            ValidationError: バリデーションエラー
            DuplicateResourceError: タイトル重複
        """
        # パラメータ取得
        url: str = type_specific_params.get("url", "").strip()
        link_type: str = type_specific_params.get("link_type", "other").strip()
        site_name_raw = type_specific_params.get("site_name")
        site_name: str = site_name_raw.strip() if site_name_raw else ""
        description_raw = type_specific_params.get("description")
        description: str = description_raw.strip() if description_raw else ""

        if not url:
            raise ValidationError("url is required for Link asset")

        metadata = metadata or {}
        identity_type, identity_key = AssetIdentityService.build_link_identity(url)
        await AssetIdentityService.ensure_unique_identity(
            service.asset_repo,
            identity_type,
            identity_key,
        )

        # URL からメタデータ取得
        url_metadata = self.fetch_metadata(url=url)
        if not url_metadata:
            raise ValidationError("Failed to fetch metadata from URL")

        # タイトルが指定されていない場合、URLから取得したタイトルを使用
        if not title:
            title = url_metadata.get("title", "")
            if not title:
                # 取得できない場合はドメイン名をタイトルにする
                parsed = urlparse(url)
                title = f"Link: {parsed.netloc}"

        # site_name が指定されていない場合、URLから取得した値を使用
        if not site_name:
            site_name = url_metadata.get("site_name", "")

        # description が指定されていない場合、URLから取得した値を使用
        if not description:
            description = url_metadata.get("description", "")

        # バリデーション
        try:
            self.validate_create({
                "title": title,
                "url": url,
                "link_type": link_type,
            })
        except ValueError as e:
            raise ValidationError(str(e)) from e

        try:
            # メタデータに生成時刻を追加
            meta = dict(metadata)
            meta.update({
                "created_at": datetime.now().isoformat(),
                "source": "link",
            })

            # AssetItemLink 作成
            link_model = AssetItemLinkModel(
                url=url,
                link_type=link_type,
                site_name=site_name,
                description=description,
            )

            # AssetItem 作成
            asset_item = AssetItemModel(
                title=title,
                type=AssetType.LINK,
                identity_type=identity_type,
                identity_key=identity_key,
                meta=meta,
                storage_path="",  # LINKは物理ファイルなし
                size_bytes=0,
                note=note,
            )

            service.session.add(asset_item)
            await service.session.flush()

            link_model.asset_item_id = asset_item.id
            service.session.add(link_model)
            await service.session.commit()

            await service.session.refresh(asset_item)
            await service.session.refresh(link_model)

            return asset_item

        except Exception as e:
            await service.session.rollback()

            if isinstance(e, (ValidationError, DuplicateResourceError)):
                raise
            raise ServiceError(f"Failed to create Link asset: {str(e)}") from e

    def validate_create(self, data: Dict[str, Any]) -> None:
        """Validate link asset creation data

        Args:
            data: Validation data

        Raises:
            ValueError: Validation error
        """
        # タイトル検証
        if not data.get("title") or not data["title"].strip():
            raise ValueError("title cannot be empty")

        # URL検証
        if not data.get("url") or not data["url"].strip():
            raise ValueError("url cannot be empty")

        # link_type検証
        link_type = data.get("link_type", "other")
        if link_type not in VALID_LINK_TYPES:
            raise ValueError(
                f"link_type must be one of {VALID_LINK_TYPES}, got '{link_type}'"
            )

    def validate_update(self, data: Dict[str, Any]) -> None:
        """Validate link asset update data

        Args:
            data: Validation data

        Raises:
            ValueError: Validation error
        """
        # URL検証
        if "url" in data:
            url = data["url"]
            if url is not None and (not url or not url.strip()):
                raise ValueError("url cannot be empty string")

        # link_type検証
        if "link_type" in data:
            link_type = data["link_type"]
            if link_type is not None and link_type not in VALID_LINK_TYPES:
                raise ValueError(
                    f"link_type must be one of {VALID_LINK_TYPES}, got '{link_type}'"
                )

        # 更新可能フィールドチェック
        invalid_fields = set(data.keys()) - self.ALLOWED_UPDATE_FIELDS - {"type", "title"}
        if invalid_fields:
            raise ValueError(
                f"Invalid fields for link update: {invalid_fields}. "
                f"Allowed fields: {self.ALLOWED_UPDATE_FIELDS}"
            )

    def apply_update(self, asset_item: AssetItemModel, data: Dict[str, Any]) -> None:
        """Apply update to link asset

        Args:
            asset_item: AssetItemModel instance
            data: Update data (exclude_unset=True)
        """
        # AssetItemLink 更新
        if not asset_item.link:
            raise ValueError("Asset item does not have link details")

        link_model = asset_item.link

        # link 固有フィールドの更新
        if "url" in data:
            link_model.url = data["url"]

        if "link_type" in data:
            link_model.link_type = data["link_type"]

        if "site_name" in data:
            link_model.site_name = data["site_name"]

        if "description" in data:
            link_model.description = data["description"]

        # note は AssetItem に保存（既に呼び出し元で処理済み）

    def fetch_metadata(self, **kwargs) -> Optional[Dict[str, Any]]:
        """URL からメタデータを取得

        Args:
            url: リンクURL (required)

        Returns:
            メタデータ辞書（title, site_name, description）
            取得失敗の場合は最小限のデータを返す
        """
        url = kwargs.get('url')

        if not url:
            return None

        # URL からメタデータを抽出
        try:
            metadata = self._fetch_from_url(url)
            return {
                'title': metadata.get('title', ''),
                'site_name': metadata.get('site_name', ''),
                'description': metadata.get('description', ''),
            }
        except Exception:
            # 取得失敗時はフォールバック
            parsed = urlparse(url)
            return {
                'title': '',
                'site_name': parsed.netloc,
                'description': '',
            }

    def _is_valid_url(self, url: str) -> bool:
        """URL の形式チェック

        Args:
            url: チェック対象のURL

        Returns:
            True if valid URL, False otherwise
        """
        try:
            result = urlparse(url)
            return all([result.scheme, result.netloc]) and result.scheme in ('http', 'https')
        except Exception:
            return False

    def _fetch_from_url(self, url: str) -> Dict[str, Any]:
        """URL からHTMLを取得してメタデータを抽出

        Args:
            url: 対象URL

        Returns:
            メタデータ辞書

        Raises:
            Exception: HTTP request 失敗
        """
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }

        response = requests.get(url, headers=headers, timeout=self.timeout)
        response.raise_for_status()

        soup = BeautifulSoup(response.content, 'html.parser')

        # タイトル取得（優先順位：og:title > twitter:title > title タグ > h1）
        title = ''

        # Open Graph title
        og_title = soup.find('meta', property='og:title')
        if og_title and og_title.get('content'):
            title = og_title['content']

        # Twitter title
        if not title:
            twitter_title = soup.find('meta', attrs={'name': 'twitter:title'})
            if twitter_title and twitter_title.get('content'):
                title = twitter_title['content']

        # title タグ
        if not title and soup.title:
            title = soup.title.string

        # h1 タグ
        if not title:
            h1 = soup.find('h1')
            if h1:
                title = h1.get_text(strip=True)

        # サイト名取得
        site_name = ''
        og_site_name = soup.find('meta', property='og:site_name')
        if og_site_name and og_site_name.get('content'):
            site_name = og_site_name['content']
        else:
            # フォールバック: ドメイン名
            parsed = urlparse(url)
            site_name = parsed.netloc

        # 説明取得
        description = ''
        og_description = soup.find('meta', property='og:description')
        if og_description and og_description.get('content'):
            description = og_description['content']
        else:
            meta_description = soup.find('meta', attrs={'name': 'description'})
            if meta_description and meta_description.get('content'):
                description = meta_description['content']

        return {
            'title': title.strip() if title else '',
            'site_name': site_name.strip() if site_name else '',
            'description': description.strip() if description else '',
        }
