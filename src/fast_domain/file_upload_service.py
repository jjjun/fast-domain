import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Union

from fastapi import UploadFile
from starlette.datastructures import UploadFile as StarletteUploadFile
import mimetypes

from fast_domain.config import config as default_config
from fast_domain.exceptions import (
    FileSizeExceededError,
    InvalidFileExtensionError,
    InvalidMimeTypeError,
    MissingFilenameError,
)


def _relative_to_data_root(path: str, data_root: str) -> Path:
    """Return ``path`` relative to the configured data root if possible."""

    path_obj = Path(path)
    data_root_path = Path(data_root)

    try:
        return path_obj.relative_to(data_root_path)
    except ValueError:
        # Fallback to just the name to preserve directory structure best-effort
        return Path(path_obj.name)


_DEFAULT_DATA_ROOT = Path(default_config.data_path)
_RELATIVE_UPLOAD_DIR = _relative_to_data_root(default_config.upload_path, default_config.data_path)
_RELATIVE_ANI_VIDEO_DIR = _relative_to_data_root(default_config.upload_ani_video_path, default_config.data_path)
_RELATIVE_ANI_WIKI_DIR = _relative_to_data_root(default_config.upload_ani_wiki_path, default_config.data_path)
_RELATIVE_GENERAL_DIR = _relative_to_data_root(default_config.upload_general_path, default_config.data_path)


# ファイル保存関連の定数管理
class FileUploadConfig:
    """ファイルアップロード設定の定数管理クラス"""

    _data_root: Path = Path(default_config.data_path)
    BASE_UPLOAD_DIR: Path = Path(default_config.upload_path)
    ANI_VIDEO_DIR: Path = Path(default_config.upload_ani_video_path)
    ANI_WIKI_DIR: Path = Path(default_config.upload_ani_wiki_path)
    GENERAL_DIR: Path = Path(default_config.upload_general_path)

    # ファイル制限設定
    MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB
    MAX_FILES_PER_UPLOAD = 10  # 一度にアップロード可能なファイル数

    # 許可する拡張子
    ALLOWED_EXTENSIONS = {
        '.jpg', '.jpeg', '.png', '.gif', '.webp',  # 画像
        '.mp4', '.webm', '.mov', '.avi',           # 動画
        '.mp3', '.wav', '.ogg',                    # 音声
        '.pdf', '.txt', '.md'                      # ドキュメント
    }

    # 許可するMIME型
    ALLOWED_MIME_TYPES = {
        'image/jpeg', 'image/png', 'image/gif', 'image/webp',
        'video/mp4', 'video/webm', 'video/quicktime', 'video/x-msvideo',
        'audio/mpeg', 'audio/wav', 'audio/ogg',
        'application/pdf', 'text/plain', 'text/markdown'
    }

    @classmethod
    def get_category_dir(cls, category: str) -> Path:
        """
        カテゴリに応じたディレクトリパスを取得

        Args:
            category: カテゴリ名（例: "ani_video", "ani_wiki", "general"）

        Returns:
            カテゴリディレクトリのパス
        """
        if category.startswith("ani_video"):
            return Path(cls.ANI_VIDEO_DIR)
        elif category.startswith("ani_wiki"):
            return Path(cls.ANI_WIKI_DIR)
        else:
            return Path(cls.GENERAL_DIR)


def set_data_root(data_root: Union[str, Path]) -> None:
    """Update the data root and derived upload directories for tests or runtime overrides."""

    data_root_path = Path(data_root)
    FileUploadConfig._data_root = data_root_path
    FileUploadConfig.BASE_UPLOAD_DIR = data_root_path / _RELATIVE_UPLOAD_DIR
    FileUploadConfig.ANI_VIDEO_DIR = data_root_path / _RELATIVE_ANI_VIDEO_DIR
    FileUploadConfig.ANI_WIKI_DIR = data_root_path / _RELATIVE_ANI_WIKI_DIR
    FileUploadConfig.GENERAL_DIR = data_root_path / _RELATIVE_GENERAL_DIR

    for directory in (
        FileUploadConfig.BASE_UPLOAD_DIR,
        FileUploadConfig.ANI_VIDEO_DIR,
        FileUploadConfig.ANI_WIKI_DIR,
        FileUploadConfig.GENERAL_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)


def reset_data_root() -> None:
    """Reset the data root to the default configuration value."""

    set_data_root(_DEFAULT_DATA_ROOT)


class FileUploadService:
    """ファイルアップロード処理を担当するサービス"""

    def __init__(self):
        pass

    def validate_file(self, file: UploadFile) -> None:
        """
        ファイルの検証を行う

        Args:
            file: アップロードファイル

        Raises:
            MissingFilenameError: ファイル名が提供されていない場合
            InvalidFileExtensionError: 許可されていない拡張子の場合
            InvalidMimeTypeError: 許可されていないMIME型の場合
        """
        if not file.filename:
            raise MissingFilenameError()

        # 拡張子チェック
        file_ext = Path(file.filename).suffix.lower()
        if file_ext not in FileUploadConfig.ALLOWED_EXTENSIONS:
            raise InvalidFileExtensionError(file_ext, FileUploadConfig.ALLOWED_EXTENSIONS)

        # MIME型チェック（推測ベース）
        mime_type, _ = mimetypes.guess_type(file.filename)
        if mime_type and mime_type not in FileUploadConfig.ALLOWED_MIME_TYPES:
            raise InvalidMimeTypeError(mime_type)

    def generate_safe_filename(self, original_filename: str, category: str = "general") -> str:
        """
        重複を避ける安全なファイル名を生成

        Args:
            original_filename: 元のファイル名
            category: カテゴリ（ファイル名のプレフィックスとして使用）

        Returns:
            安全なファイル名
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        unique_id = str(uuid.uuid4())[:8]
        file_ext = Path(original_filename).suffix.lower()

        # カテゴリを含めたファイル名生成（スラッシュをアンダースコアに変換）
        safe_category = category.replace('/', '_')
        safe_filename = f"{safe_category}_{timestamp}_{unique_id}{file_ext}"
        return safe_filename

    def get_upload_path(self, category: str, filename: str) -> Path:
        """
        アップロード先の絶対パスを取得

        Args:
            category: カテゴリ（例: "ani_video/123"）
            filename: ファイル名

        Returns:
            アップロード先の絶対パス
        """
        # カテゴリディレクトリを取得
        category_base_dir = FileUploadConfig.get_category_dir(category)

        # サブカテゴリの処理（例: "ani_video/123" → "ani_video" + "/123"）
        if "/" in category:
            parts = category.split("/")
            sub_path = "/".join(parts[1:])  # "123"
            upload_dir = category_base_dir / sub_path
        else:
            upload_dir = category_base_dir

        # ディレクトリを作成
        upload_dir.mkdir(parents=True, exist_ok=True)
        return upload_dir / filename

    def get_relative_path(self, absolute_path: Path) -> str:
        """
        絶対パスから相対パス（BASE_UPLOAD_DIR からの相対パス）を取得

        uploads/ プレフィックスを含まない相対パスを返す。
        これにより、データベースに保存されるパスはビジネスロジックのみを表現し、
        インフラ層の実装詳細（uploads ディレクトリ）を含まない。

        Args:
            absolute_path: 絶対パス

        Returns:
            相対パス文字列（例: "general/generated/file.mp3"）
        """
        try:
            # BASE_UPLOAD_DIR からの相対パス（uploads/ を含まない）
            relative_path = absolute_path.relative_to(FileUploadConfig.BASE_UPLOAD_DIR)
            return str(relative_path).replace('\\', '/')  # Windowsのパス区切り文字を統一
        except ValueError:
            # 相対パスが取得できない場合はファイル名のみを返す
            return str(absolute_path.name)

    async def save_file(self, file: UploadFile, file_path: Path) -> Dict[str, Any]:
        """
        ファイルを保存し、メタデータを返す

        Args:
            file: アップロードファイル
            file_path: 保存先の絶対パス

        Returns:
            ファイル情報の辞書（相対パスを含む）

        Raises:
            FileSizeExceededError: ファイルサイズが上限を超えている場合
        """
        # ファイル内容を読み取り
        contents = await file.read()

        # サイズチェック
        if len(contents) > FileUploadConfig.MAX_FILE_SIZE:
            raise FileSizeExceededError(len(contents), FileUploadConfig.MAX_FILE_SIZE)

        # ファイル保存（同期処理）
        with open(file_path, 'wb') as f:
            f.write(contents)

        # MIME型を推測
        mime_type, _ = mimetypes.guess_type(file.filename)

        # 相対パスを取得（DBに保存用）
        relative_path = self.get_relative_path(file_path)

        return {
            "file_path": str(file_path),           # 絶対パス（内部処理用）
            "relative_path": relative_path,        # 相対パス（DBに保存用）
            "original_filename": file.filename,    # 元のファイル名
            "file_size": len(contents),           # ファイルサイズ（バイト）
            "mime_type": mime_type,               # MIME型
            "file_extension": file_path.suffix.lower()  # 拡張子
        }

    async def upload_file(
        self,
        file: Union[UploadFile, bytes],
        category: str = "general",
        custom_filename: Optional[str] = None,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        ファイルをアップロードし、メタデータを返す

        UploadFile と bytes の両方に対応します。

        Args:
            file: UploadFile または bytes
            category: ファイルのカテゴリ（フォルダ構造に使用）
            custom_filename: カスタムファイル名（指定しない場合は自動生成）
            filename: file が bytes の場合の元ファイル名（拡張子判定用、必須）
            content_type: file が bytes の場合のMIMEタイプ（省略時は filename から推測）

        Returns:
            ファイル情報の辞書（相対パスを含む）

        Raises:
            ValueError: file が bytes だが filename が指定されていない場合
            FileSizeExceededError: ファイルサイズが上限を超えている場合
            InvalidFileExtensionError: 許可されていない拡張子の場合（UploadFile のみ）
            InvalidMimeTypeError: 許可されていないMIME型の場合（UploadFile のみ）
        """
        # TODO: FastAPI の UploadFile と Starlette の UploadFile が異なるクラスとして扱われる問題
        # isinstance(file, UploadFile) が False になる場合がある
        # 根本原因を調査して、適切な型チェック方法を確立する必要がある
        # 関連: https://github.com/tiangolo/fastapi/issues/...

        # UploadFile (FastAPI または Starlette) の処理
        if isinstance(file, (UploadFile, StarletteUploadFile)):
            # UploadFile の処理
            self.validate_file(file)

            if custom_filename:
                safe_filename = custom_filename
            else:
                safe_filename = self.generate_safe_filename(
                    file.filename,
                    category.replace('/', '_')
                )

            file_path = self.get_upload_path(category, safe_filename)
            return await self.save_file(file, file_path)

        elif isinstance(file, bytes):
            # bytes の処理
            if not filename:
                raise ValueError("filename is required when file is bytes")

            data = file

            # サイズチェック
            if len(data) > FileUploadConfig.MAX_FILE_SIZE:
                raise FileSizeExceededError(len(data), FileUploadConfig.MAX_FILE_SIZE)

            # ファイル名生成
            if custom_filename:
                safe_filename = custom_filename
            else:
                safe_filename = self.generate_safe_filename(
                    filename,
                    category.replace('/', '_')
                )

            # アップロード先パス取得
            file_path = self.get_upload_path(category, safe_filename)

            # ファイル保存
            with open(file_path, 'wb') as f:
                f.write(data)

            # MIME型を推測
            if content_type is None:
                content_type, _ = mimetypes.guess_type(filename)

            # 相対パスを取得
            relative_path = self.get_relative_path(file_path)

            return {
                "file_path": str(file_path),
                "relative_path": relative_path,
                "original_filename": filename,
                "file_size": len(data),
                "mime_type": content_type,
                "file_extension": file_path.suffix.lower()
            }

        else:
            # 予期しない型の場合はエラー
            raise TypeError(
                f"Unsupported file type: {type(file).__name__} from module {type(file).__module__}. "
                f"Expected UploadFile (fastapi.UploadFile or starlette.datastructures.UploadFile) or bytes."
            )

    def delete_file(self, file_path: str) -> bool:
        """
        ファイルを削除

        Args:
            file_path: 削除するファイルのパス（相対パスまたは絶対パス）

        Returns:
            削除成功時True、失敗時False
        """
        try:
            # 相対パスの場合は絶対パスに変換
            path = Path(file_path)
            if not path.is_absolute():
                cleaned_path = str(path).replace('\\', '/').lstrip('/')
                uploads_prefix = f"{FileUploadConfig.BASE_UPLOAD_DIR.name}/"
                if cleaned_path.startswith(uploads_prefix):
                    cleaned_path = cleaned_path[len(uploads_prefix):]
                path = FileUploadConfig.BASE_UPLOAD_DIR / cleaned_path

            if path.exists():
                path.unlink()
                return True
            return False
        except Exception:
            return False

    def get_resource_type_from_mime(self, mime_type: str) -> str:
        """
        MIME型からリソースタイプを自動判定

        Args:
            mime_type: MIME型

        Returns:
            リソースタイプ文字列
        """
        if mime_type:
            if mime_type.startswith('image/'):
                return 'image'
            elif mime_type.startswith('video/'):
                return 'video'
            elif mime_type.startswith('audio/'):
                return 'audio'
            elif mime_type == 'application/pdf':
                return 'document'
        return 'file'


# シングルトンインスタンス
# 注意: このインスタンスは設定クラス（FileUploadConfig）の定数を使用します
file_upload_service = FileUploadService()
