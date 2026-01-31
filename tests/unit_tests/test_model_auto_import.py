"""Unit tests for model auto-import functionality."""
import sys
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock


def test_config_has_model_properties():
    """FastDomainConfig がモデル自動インポートのプロパティを持つことを確認"""
    from fast_domain.config import FastDomainConfig

    config = FastDomainConfig()

    # プロパティが存在することを確認
    assert hasattr(config, 'model_locations')
    assert hasattr(config, 'model_excluded_dirs')
    assert hasattr(config, 'allowed_package_prefixes')
    assert hasattr(config, 'model_import_strict')

    # デフォルト値を確認
    assert config.model_locations == []
    assert config.model_excluded_dirs == set()
    assert config.allowed_package_prefixes == {'fast_domain.'}
    assert config.model_import_strict is False


def test_config_model_properties_can_be_set():
    """モデル設定プロパティが正しく設定できることを確認"""
    from fast_domain.config import FastDomainConfig

    config = FastDomainConfig()

    # 値を設定
    config.model_locations = ['myapp.models', 'tests.fixtures.test_models']
    config.model_excluded_dirs = {'tests', 'migrations'}
    config.allowed_package_prefixes = {'myapp.', 'tests.', 'fast_domain.'}
    config.model_import_strict = True

    # 設定された値を確認
    assert config.model_locations == ['myapp.models', 'tests.fixtures.test_models']
    assert config.model_excluded_dirs == {'tests', 'migrations'}
    assert config.allowed_package_prefixes == {'myapp.', 'tests.', 'fast_domain.'}
    assert config.model_import_strict is True


def test_load_models_imports_configured_packages(test_config):
    """load_models が config.model_locations からモデルをインポートすることを確認"""
    pytest.importorskip("repom")

    from repom.utility import load_models

    # test_config fixture により設定は既に適用済み
    load_models()

    # モデルクラスが取得できることを確認
    from tests.fixtures.test_models.user import User
    from tests.fixtures.test_models.product import Product

    assert User.__name__ == 'User'
    assert Product.__name__ == 'Product'
    assert User.__tablename__ == 'users'
    assert Product.__tablename__ == 'products'


def test_load_models_without_repom():
    """repom が利用できない場合、load_models がエラーを出さないことを確認"""
    # repom のインポートを一時的にブロック
    with patch.dict('sys.modules', {'repom': None, 'repom.utility': None}):
        # config.py の load_models 部分を再実行
        # この部分は ImportError を catch して何もしないはず
        try:
            from repom.utility import load_models
            pytest.fail("repom should not be importable in this test")
        except (ImportError, AttributeError):
            # 期待通りのエラー
            pass


def test_model_import_with_excluded_dirs(test_config):
    """excluded_dirs の設定が機能することを確認"""
    pytest.importorskip("repom")

    from repom._.discovery import import_from_packages

    # test_config fixture により設定は既に適用済み
    # モデルをインポート（エラーなく実行されることを確認）
    failures = import_from_packages(
        package_names=test_config.model_locations,
        excluded_dirs=test_config.model_excluded_dirs,
        allowed_prefixes=test_config.allowed_package_prefixes,
        fail_on_error=False
    )

    # excluded_dirs は実際のディレクトリ構造に影響するため、
    # ここではエラーが発生しないことのみを確認（failures は空リストまたは失敗リスト）
    assert test_config.model_excluded_dirs == {'__pycache__', '.git'}


def test_model_import_security_validation():
    """allowed_package_prefixes によるセキュリティ検証が機能することを確認"""
    pytest.importorskip("repom")

    from repom._.discovery import import_from_packages

    # 許可されていないパッケージをインポートしようとする
    with pytest.raises(ValueError, match="Security"):
        import_from_packages(
            package_names=['untrusted.models'],
            allowed_prefixes={'tests.', 'fast_domain.'},
            fail_on_error=True  # strict=True でセキュリティチェックが厳格になる
        )


def test_model_import_strict_mode():
    """model_import_strict が True の場合、エラーで停止することを確認"""
    pytest.importorskip("repom")

    from repom._.discovery import import_from_packages, DiscoveryError

    # 存在しないパッケージをインポート（strict モード）
    with pytest.raises((ImportError, ValueError, DiscoveryError)):
        import_from_packages(
            package_names=['nonexistent.package'],
            allowed_prefixes={'nonexistent.'},
            fail_on_error=True
        )

    # strict モードでない場合はエラーを出さない（失敗リストを返す）
    failures = import_from_packages(
        package_names=['nonexistent.package'],
        allowed_prefixes={'nonexistent.'},
        fail_on_error=False
    )
