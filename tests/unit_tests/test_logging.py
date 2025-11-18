"""Tests for logging configuration."""
import logging
import tempfile
from pathlib import Path

from fast_domain.logging_config import setup_logging, get_logger


class TestLoggingConfig:
    """Test logging configuration setup."""

    def test_setup_logging_with_file(self):
        """ログファイルへの出力が正しく設定される"""
        with tempfile.NamedTemporaryFile(suffix='.log', delete=False) as f:
            log_file_path = f.name

        try:
            setup_logging(log_file_path=log_file_path, level=logging.INFO)

            # ロガーを取得してログを出力
            logger = get_logger(__name__)
            test_message = "Test log message"
            logger.info(test_message)

            # ハンドラをクリアしてファイルを解放
            logging.getLogger().handlers.clear()

            # ファイルに書き込まれたことを確認
            log_content = Path(log_file_path).read_text(encoding='utf-8')
            assert test_message in log_content
            assert "INFO" in log_content
        finally:
            # クリーンアップ
            Path(log_file_path).unlink(missing_ok=True)

    def test_setup_logging_without_file(self):
        """ファイル出力なしでも正常に動作する"""
        setup_logging(log_file_path=None, level=logging.INFO, console=False)

        logger = get_logger(__name__)
        # エラーが発生しないことを確認
        logger.info("Test without file")

        # クリーンアップ
        logging.getLogger().handlers.clear()

    def test_setup_logging_creates_log_directory(self):
        """ログディレクトリが自動的に作成される"""
        with tempfile.TemporaryDirectory() as tmpdir:
            log_file_path = Path(tmpdir) / "subdir" / "logs" / "test.log"

            # ディレクトリが存在しない状態で setup_logging を呼ぶ
            setup_logging(log_file_path=str(log_file_path), level=logging.INFO)

            # ディレクトリが作成されることを確認
            assert log_file_path.parent.exists()

            # ログが書き込めることを確認
            logger = get_logger(__name__)
            logger.info("Test message")

            # ハンドラをクリアしてファイルを解放
            logging.getLogger().handlers.clear()

            assert log_file_path.exists()

    def test_get_logger_returns_logger(self):
        """get_logger が正しい Logger を返す"""
        logger = get_logger("test_logger")
        assert isinstance(logger, logging.Logger)
        assert logger.name == "test_logger"

    def test_logging_level_control(self):
        """ログレベルが正しく制御される"""
        with tempfile.NamedTemporaryFile(suffix='.log', delete=False) as f:
            log_file_path = f.name

        try:
            # INFO レベルで設定
            setup_logging(log_file_path=log_file_path, level=logging.INFO)

            logger = get_logger(__name__)
            logger.debug("Debug message")  # 出力されない
            logger.info("Info message")     # 出力される

            # ハンドラをクリアしてファイルを解放
            logging.getLogger().handlers.clear()

            log_content = Path(log_file_path).read_text(encoding='utf-8')
            assert "Debug message" not in log_content
            assert "Info message" in log_content
        finally:
            Path(log_file_path).unlink(missing_ok=True)
