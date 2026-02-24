"""Integration Tests for Arq Redis pool creation."""

import pytest
from fast_domain.config import config as fast_domain_config
from repom.config import config as repom_config


class TestArqPoolCreation:
    """Arq Redis プール生成テスト"""

    def test_arq_config_uses_repom_redis_config(self):
        """ArqConfig が RepomConfig の Redis 設定を統合的に使用しているか"""
        # arq と repom が同じ Redis インスタンスを共有（統合性チェック）
        assert fast_domain_config.arq.redis_host == repom_config.redis.host
        assert fast_domain_config.arq.redis_port == repom_config.redis.port
        assert fast_domain_config.arq.redis_database == repom_config.redis.database

    def test_arq_config_redis_container_name_is_correct(self):
        """Redis コンテナ名が fast_domain_redis に設定されている"""
        container_name = repom_config.redis.container.get_container_name()
        assert container_name == "fast_domain_redis"

    def test_arq_enable_flag_exists(self):
        """Arq enable フラグが存在し boolean 型"""
        assert hasattr(fast_domain_config.arq, "enable")
        assert isinstance(fast_domain_config.arq.enable, bool)

    def test_arq_redis_settings_accessible(self):
        """Arq が必要な Redis 設定にアクセス可能"""
        # ホスト
        host = repom_config.redis.host
        assert isinstance(host, str)

        # ポート
        port = repom_config.redis.port
        assert isinstance(port, int)
        assert port > 0

        # DB番号
        db = repom_config.redis.database
        assert isinstance(db, int)
        assert db >= 0
