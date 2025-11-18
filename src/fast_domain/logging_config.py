"""Central logging configuration for fast-domain.

このモジュールは fast-domain 全体のログ設定を一元管理します。
アプリケーション起動時に setup_logging() を呼び出してください。
"""
import logging
import sys
from pathlib import Path
from typing import Optional


def setup_logging(
    log_file_path: Optional[str] = None,
    level: int = logging.INFO,
    console: bool = True,
) -> None:
    """fast-domain のログ設定を一元管理

    Args:
        log_file_path: ログファイルのパス。None の場合はファイル出力なし
        level: ログレベル（デフォルト: INFO）
        console: コンソール出力を有効にするか（デフォルト: True）

    Examples:
        >>> from fast_domain.config import config
        >>> from fast_domain.logging_config import setup_logging
        >>> setup_logging(log_file_path=config.log_file_path)
    """
    # ルートロガーの設定をクリア（既存の設定をリセット）
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(level)

    # フォーマッターの設定
    formatter = logging.Formatter(
        fmt='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    handlers = []

    # コンソール出力
    if console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_handler.setFormatter(formatter)
        handlers.append(console_handler)

    # ファイル出力
    if log_file_path:
        # ログディレクトリが存在しない場合は作成
        log_path = Path(log_file_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)

        file_handler = logging.FileHandler(log_file_path, encoding='utf-8')
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        handlers.append(file_handler)

    # ハンドラーを追加
    for handler in handlers:
        root_logger.addHandler(handler)

    # fast_domain パッケージのロガーを設定
    fast_domain_logger = logging.getLogger('fast_domain')
    fast_domain_logger.setLevel(level)


def get_logger(name: str) -> logging.Logger:
    """指定された名前のロガーを取得

    Args:
        name: ロガー名（通常は __name__ を渡す）

    Returns:
        logging.Logger: 設定済みのロガー

    Examples:
        >>> logger = get_logger(__name__)
        >>> logger.info("Application started")
    """
    return logging.getLogger(name)


__all__ = ['setup_logging', 'get_logger']
