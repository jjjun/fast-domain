"""Logging utilities for fast-domain (Hybrid Package Approach).

fast-domain はハイブリッド型パッケージです：
- CLI ツール: `poetry run server`
- ライブラリ: `from fast_domain.endpoints import list_endpoint`

ロギング戦略（優先順位）:
1. アプリケーション側の logging.basicConfig() または dictConfig()（最優先）
2. fast-domain のデフォルト設定（config.log_file_path を使用）

詳細は docs/guides/logging_guide.md を参照してください。
"""
import logging
from pathlib import Path

from repom.logging import make_timed_rotating_handler

# グローバル初期化フラグ（一度だけ初期化）
_logger_initialized = False


def _has_logging_handlers(logger_name: str) -> bool:
    """アプリ側または package root に handler が設定済みか判定する。"""
    root_handlers = [
        handler
        for handler in logging.getLogger().handlers
        if not type(handler).__module__.startswith('_pytest.')
    ]
    return bool(logging.getLogger(logger_name).handlers or root_handlers)


def get_logger(name: str) -> logging.Logger:
    """fast-domain 用のロガーを取得（ハイブリッドアプローチ）

    このロガーは以下の動作をします：
    1. アプリケーション側がログ設定済み → そのまま使用
    2. ログ設定なし → fast-domain のデフォルト設定を適用

    Args:
        name: ロガー名（通常は __name__ を渡す）

    Returns:
        logging.Logger: 設定済みのロガー

    Examples:
        >>> from fast_domain.logging import get_logger
        >>> logger = get_logger(__name__)
        >>> logger.info("Router discovered")

    Note:
        アプリケーション側でログ設定を行う場合:

        >>> import logging
        >>> logging.basicConfig(
        ...     level=logging.INFO,
        ...     handlers=[
        ...         logging.FileHandler('app.log'),
        ...         logging.StreamHandler()
        ...     ]
        ... )
    """
    global _logger_initialized

    logger = logging.getLogger(f'fast_domain.{name}')

    if not _logger_initialized:
        _logger_initialized = True

        # fast-domain / root logger にハンドラーがない場合のみ、デフォルト設定を追加
        if not _has_logging_handlers('fast_domain'):
            # config.log_file_path を使ってデフォルト設定
            from fast_domain.config import config
            package_root_logger = logging.getLogger('fast_domain')

            log_file_path = config.log_file_path

            if isinstance(log_file_path, (str, Path)) and log_file_path:
                # ログレベルを設定
                package_root_logger.setLevel(logging.DEBUG)

                # 日次ローテーションファイルハンドラーを追加
                file_handler = make_timed_rotating_handler(str(log_file_path))
                file_handler.setLevel(logging.DEBUG)
                file_handler.setFormatter(
                    logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
                )
                package_root_logger.addHandler(file_handler)

                # コンソール出力を追加（CLI ツール用）
                console_handler = logging.StreamHandler()
                console_handler.setLevel(logging.INFO)
                console_handler.setFormatter(
                    logging.Formatter('%(levelname)s: %(message)s')
                )
                package_root_logger.addHandler(console_handler)

    return logger


__all__ = ['get_logger']
