"""Configuration helpers for file uploads.

このモジュールはアップロードディレクトリの設定と、
テストや実行時にデータルートを切り替えるためのユーティリティを提供する。
"""
from __future__ import annotations

from pathlib import Path
from typing import Union

from fast_domain.config import config as default_config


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
_RELATIVE_UPLOAD_DIR = _relative_to_data_root(
    default_config.upload_path, default_config.data_path
)
_RELATIVE_GENERAL_DIR = _relative_to_data_root(
    default_config.upload_general_path, default_config.data_path
)


class FileUploadConfig:
    """ファイルアップロード設定の定数管理クラス"""

    _data_root: Path = Path(default_config.data_path)
    BASE_UPLOAD_DIR: Path = Path(default_config.upload_path)
    GENERAL_DIR: Path = Path(default_config.upload_general_path)

    # ファイル制限設定
    MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB
    MAX_FILES_PER_UPLOAD = 10  # 一度にアップロード可能なファイル数

    # 許可する拡張子
    ALLOWED_EXTENSIONS = {
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".webp",
        # 画像
        ".mp4",
        ".webm",
        ".mov",
        ".avi",
        # 動画
        ".mp3",
        ".wav",
        ".ogg",
        # 音声
        ".pdf",
        ".txt",
        ".md",
        # ドキュメント
    }

    # 許可するMIME型
    ALLOWED_MIME_TYPES = {
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
        "video/mp4",
        "video/webm",
        "video/quicktime",
        "video/x-msvideo",
        "audio/mpeg",
        "audio/wav",
        "audio/ogg",
        "application/pdf",
        "text/plain",
        "text/markdown",
    }

    @classmethod
    def get_category_dir(cls, category: str) -> Path:
        """
        カテゴリに応じたディレクトリパスを取得

        Args:
            category: カテゴリ名（例: "general"）

        Returns:
            カテゴリディレクトリのパス
        """

        return Path(cls.GENERAL_DIR)


def set_data_root(data_root: Union[str, Path]) -> None:
    """Update the data root and derived upload directories."""

    data_root_path = Path(data_root)
    FileUploadConfig._data_root = data_root_path
    FileUploadConfig.BASE_UPLOAD_DIR = data_root_path / _RELATIVE_UPLOAD_DIR
    FileUploadConfig.GENERAL_DIR = data_root_path / _RELATIVE_GENERAL_DIR

    for directory in (
        FileUploadConfig.BASE_UPLOAD_DIR,
        FileUploadConfig.GENERAL_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)


def reset_data_root() -> None:
    """Reset the data root to the default configuration value."""

    set_data_root(_DEFAULT_DATA_ROOT)


__all__ = [
    "FileUploadConfig",
    "reset_data_root",
    "set_data_root",
]
