"""Tests for hybrid logging configuration."""
import logging
from unittest.mock import MagicMock

from fast_domain.logging import get_logger


class TestHybridLogging:
    """Test hybrid logging approach (repom pattern)."""

    def teardown_method(self):
        """各テスト後にグローバル状態をクリア"""
        # fast_domain のロガーをクリア
        fast_domain_logger = logging.getLogger('fast_domain')
        for handler in fast_domain_logger.handlers[:]:
            handler.close()
            fast_domain_logger.removeHandler(handler)

        # グローバル初期化フラグをリセット
        import fast_domain.logging as logging_module
        logging_module._logger_initialized = False

    def test_get_logger_returns_correct_logger(self):
        """get_logger が正しい Logger を返す"""
        logger = get_logger("test_module")
        assert isinstance(logger, logging.Logger)
        assert logger.name == "fast_domain.test_module"

    def test_get_logger_with_existing_handlers_does_not_add_more(self):
        """既存のハンドラーがある場合、追加のハンドラーを設定しない"""
        # アプリケーション側でログ設定（事前にハンドラーを追加）
        fast_domain_logger = logging.getLogger('fast_domain')
        app_handler = logging.StreamHandler()
        fast_domain_logger.addHandler(app_handler)

        # get_logger() を呼ぶ
        logger = get_logger(__name__)

        # ハンドラーは1つのまま（追加されない）
        assert len(fast_domain_logger.handlers) == 1
        assert fast_domain_logger.handlers[0] is app_handler

    def test_multiple_get_logger_calls_same_logger(self):
        """get_logger を複数回呼んでも同じロガーインスタンスが返される"""
        logger1 = get_logger("module1")
        logger2 = get_logger("module1")

        # 同じインスタンス
        assert logger1 is logger2
        assert logger1.name == "fast_domain.module1"

    def test_get_logger_namespace_isolation(self):
        """get_logger が fast_domain 名前空間を使用する"""
        logger1 = get_logger("test1")
        logger2 = get_logger("test2")

        # 異なる名前空間
        assert logger1.name == "fast_domain.test1"
        assert logger2.name == "fast_domain.test2"

        # fast_domain のサブロガー
        assert logger1.parent.name == "fast_domain"
        assert logger2.parent.name == "fast_domain"

    def test_get_logger_ignores_non_pathlike_log_file_path(self, monkeypatch):
        """log_file_path が path-like でない場合はハンドラーを追加しない"""
        fast_domain_logger = logging.getLogger('fast_domain')

        from fast_domain.config import config
        monkeypatch.setattr(
            config.__class__,
            'log_file_path',
            property(lambda self: MagicMock()),
        )

        logger = get_logger("test_invalid_path")

        assert logger.name == "fast_domain.test_invalid_path"
        assert len(fast_domain_logger.handlers) == 0
