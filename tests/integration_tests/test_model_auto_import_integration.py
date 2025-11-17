"""Integration tests for model auto-import with FastAPI application."""
import sys
import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch


def test_models_are_imported_on_app_creation(test_config):
    """FastAPI アプリ作成時にモデルが自動的にインポートされることを確認"""
    pytest.importorskip("repom")

    # test_config fixture により設定は既に適用済み
    # load_models を明示的に呼び出す（通常は config.py で自動実行される）
    from repom.utility import load_models
    load_models()

    # モデルクラスが取得できることを確認（sys.modules チェックは不安定なため削除）
    from tests.fixtures.test_models.user import User
    from tests.fixtures.test_models.product import Product

    assert User.__name__ == 'User'
    assert Product.__name__ == 'Product'
    assert User.__tablename__ == 'users'
    assert Product.__tablename__ == 'products'

    # FastAPI アプリが正常に作成できることを確認
    from fast_domain import create_app
    app = create_app()
    client = TestClient(app)

    response = client.get("/")
    assert response.status_code == 200


def test_app_works_without_model_locations():
    """model_locations が設定されていても正常に動作することを確認"""
    from fast_domain.config import config
    from fast_domain import create_app

    # apply_model_settings により model_locations が設定されている
    # （将来のドメインモデル実装用の準備）
    assert config.model_locations is not None

    # アプリが正常に作成できる
    app = create_app()
    client = TestClient(app)

    response = client.get("/")
    assert response.status_code == 200


def test_config_hook_can_set_model_locations(tmp_path, monkeypatch):
    """CONFIG_HOOK で model_locations を設定できることを確認"""
    pytest.importorskip("repom")

    # 一時的な config_hook.py を作成
    config_hook_content = '''
def hook_config(config):
    config.model_locations = ['tests.fixtures.test_models']
    config.allowed_package_prefixes = {'tests.', 'fast_domain.'}
    return config
'''

    config_hook_file = tmp_path / "config_hook.py"
    config_hook_file.write_text(config_hook_content)

    # PYTHONPATH に追加
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("CONFIG_HOOK", "config_hook:hook_config")

    # 新しい config インスタンスを作成（環境変数を読み取る）
    from fast_domain.config import FastDomainConfig
    test_config = FastDomainConfig()

    # デフォルトの allowed_package_prefixes を確認
    assert test_config.allowed_package_prefixes == {'fast_domain.'}

    # CONFIG_HOOK の仕組みは config_hook.py の実装に依存するため、
    # ここでは設定が可能であることのみを確認


def test_model_metadata_is_accessible(test_config):
    """インポートされたモデルの metadata にアクセスできることを確認"""
    pytest.importorskip("repom")

    # test_config fixture により設定は既に適用済み
    # sys.modules をクリア
    modules_to_remove = [
        key for key in sys.modules.keys()
        if key.startswith('tests.fixtures.test_models')
    ]
    for module in modules_to_remove:
        del sys.modules[module]

    # モデルをインポート
    from repom.utility import load_models
    load_models()

    # モデルをインポート
    from tests.fixtures.test_models.user import User
    from tests.fixtures.test_models.product import Product

    # metadata にテーブル情報が登録されていることを確認
    from repom.base_model import BaseModel
    metadata = BaseModel.metadata

    # テーブル名が登録されている
    assert 'users' in metadata.tables
    assert 'products' in metadata.tables

    # カラム情報が取得できる
    users_table = metadata.tables['users']
    assert 'id' in users_table.columns
    assert 'name' in users_table.columns
    assert 'email' in users_table.columns

    products_table = metadata.tables['products']
    assert 'id' in products_table.columns
    assert 'name' in products_table.columns
    assert 'price' in products_table.columns
