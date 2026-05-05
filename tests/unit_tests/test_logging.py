"""Tests for hybrid logging configuration."""
import logging
from datetime import date
from unittest.mock import MagicMock

import pytest

from fast_domain.logging import get_logger
from repom.logging import DateNamedDailyFileHandler


@pytest.fixture(autouse=True)
def reset_logging_state():
    root_logger = logging.getLogger()
    original_root_handlers = list(root_logger.handlers)
    fast_domain_logger = logging.getLogger('fast_domain')

    for handler in original_root_handlers:
        root_logger.removeHandler(handler)
    for handler in fast_domain_logger.handlers[:]:
        handler.close()
        fast_domain_logger.removeHandler(handler)

    yield

    for handler in fast_domain_logger.handlers[:]:
        handler.close()
        fast_domain_logger.removeHandler(handler)
    for handler in root_logger.handlers[:]:
        if handler not in original_root_handlers:
            handler.close()
            root_logger.removeHandler(handler)
    for handler in original_root_handlers:
        if handler not in root_logger.handlers:
            root_logger.addHandler(handler)

    import fast_domain.logging as logging_module
    logging_module._logger_initialized = False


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

    def test_get_logger_with_root_handler_does_not_add_default_handler(self, tmp_path):
        """root logger にアプリ側 handler がある場合、default handler を追加しない"""
        root_logger = logging.getLogger()
        app_handler = logging.FileHandler(tmp_path / "app.log", encoding="utf-8")
        root_logger.addHandler(app_handler)

        logger = get_logger(__name__)

        assert logger.name.startswith("fast_domain.")
        assert len(logging.getLogger('fast_domain').handlers) == 0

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

    def test_default_logging_setup_uses_repom_dated_handler(self, tmp_path, monkeypatch):
        """default logging は repom の日付付き handler を使う"""
        fast_domain_logger = logging.getLogger('fast_domain')

        from fast_domain.config import config
        monkeypatch.setattr(
            config.__class__,
            'log_file_path',
            property(lambda self: tmp_path / "main"),
        )

        logger = get_logger("test_default_logging")
        logger.debug("Dated handler message")

        file_handlers = [
            handler
            for handler in fast_domain_logger.handlers
            if isinstance(handler, DateNamedDailyFileHandler)
        ]
        assert len(file_handlers) == 1
        active_log_file = tmp_path / f"main_{date.today().isoformat()}.log"
        assert active_log_file.exists()
        assert "Dated handler message" in active_log_file.read_text(encoding="utf-8")
