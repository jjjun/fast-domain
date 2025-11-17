"""
mine_server パッケージ用の例外クラス

ファイルアップロードやファイル操作に関する例外を定義します。
HTTP層から独立しており、どの環境（API、CLI、タスク）からも使用可能です。
"""


class FileServiceError(Exception):
    """ファイル操作エラーの基底クラス"""
    pass


class FileSizeExceededError(FileServiceError):
    """ファイルサイズが上限を超えている場合のエラー"""

    def __init__(self, size: int, max_size: int):
        self.size = size
        self.max_size = max_size
        super().__init__(
            f"File too large ({size} bytes). Max size: {max_size / 1024 / 1024:.1f}MB"
        )


class InvalidFileExtensionError(FileServiceError):
    """許可されていない拡張子の場合のエラー"""

    def __init__(self, extension: str, allowed_extensions: set):
        self.extension = extension
        self.allowed_extensions = allowed_extensions
        super().__init__(
            f"File extension '{extension}' not allowed. Allowed: {', '.join(sorted(allowed_extensions))}"
        )


class InvalidMimeTypeError(FileServiceError):
    """許可されていないMIME型の場合のエラー"""

    def __init__(self, mime_type: str):
        self.mime_type = mime_type
        super().__init__(f"MIME type '{mime_type}' not allowed")


class MissingFilenameError(FileServiceError):
    """ファイル名が提供されていない場合のエラー"""

    def __init__(self):
        super().__init__("No filename provided")
