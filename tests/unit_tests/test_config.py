"""Unit tests for FastDomainConfig."""
import pytest
from pathlib import Path

from fast_domain.config import FastDomainConfig


def test_config_initialization():
    """Test basic config initialization."""
    config = FastDomainConfig()
    config.root_path = str(Path(__file__).parent.parent.parent)
    config.init()

    assert config.package_name == "fast_domain"
    assert config._server_port == 8110
    assert config.router_paths is None


def test_router_paths_single():
    """Test setting single router path."""
    config = FastDomainConfig()
    config.router_paths = "src.routes"

    paths = config.get_router_paths()
    assert paths == ["src.routes"]


def test_router_paths_multiple():
    """Test setting multiple router paths."""
    config = FastDomainConfig()
    config.router_paths = ["src.routes", "myapp.api"]

    paths = config.get_router_paths()
    assert paths == ["src.routes", "myapp.api"]


def test_router_paths_comma_separated():
    """Test setting router paths with comma-separated string."""
    config = FastDomainConfig()
    config.router_paths = "src.routes, myapp.api, test.routes"

    paths = config.get_router_paths()
    assert paths == ["src.routes", "myapp.api", "test.routes"]


def test_add_router_path():
    """Test adding router path."""
    config = FastDomainConfig()

    config.add_router_path("src.routes")
    assert config.get_router_paths() == ["src.routes"]

    config.add_router_path("myapp.api")
    assert config.get_router_paths() == ["src.routes", "myapp.api"]

    # Should not add duplicate
    config.add_router_path("src.routes")
    assert config.get_router_paths() == ["src.routes", "myapp.api"]


def test_upload_paths():
    """Test upload path properties."""
    config = FastDomainConfig()
    config.root_path = str(Path(__file__).parent.parent.parent)
    config.init()

    upload_path = config.files.resolve_upload_path(config.data_path)
    upload_general_path = config.files.resolve_upload_general_path(config.data_path)
    file_upload_path = config.files.resolve_upload_kind_path(config.data_path, "file")
    asset_upload_path = config.files.resolve_upload_kind_path(config.data_path, "asset")
    anime_asset_path = config.files.resolve_upload_group_path(
        config.data_path,
        upload_kind="asset",
        group="anime",
    )

    assert upload_path is not None
    assert "uploads" in upload_path
    assert "files" in file_upload_path
    assert "assets" in asset_upload_path
    assert "files" in upload_general_path
    assert "general" in upload_general_path
    assert anime_asset_path is not None
    assert "assets" in anime_asset_path
    assert "anime" in anime_asset_path


def test_server_port_validation():
    """Test server port validation."""
    config = FastDomainConfig()

    # Valid port
    config.server_port = 8080
    assert config._server_port == 8080

    # Invalid port - too low
    with pytest.raises(ValueError, match="Server port must be between 1 and 65535"):
        config.server_port = 0

    # Invalid port - too high
    with pytest.raises(ValueError, match="Server port must be between 1 and 65535"):
        config.server_port = 65536

    # Invalid type
    with pytest.raises(ValueError, match="Server port must be an integer"):
        config.server_port = "invalid"
