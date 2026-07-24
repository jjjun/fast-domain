"""Unit tests for FastDomainConfig."""

from pathlib import Path

import pytest

import fast_domain.config as config_module
from fast_domain.config import FastDomainConfig
from fast_domain.feature_registry import FeatureDeclaration


def test_config_initialization():
    """Test basic config initialization."""
    config = FastDomainConfig()
    config.root_path = str(Path(__file__).parent.parent.parent)
    config.init()

    assert config.package_name == "fast_domain"
    assert config._server_port == 8110
    assert config.router_paths is None
    assert config.db.postgres_docker_auto_start is False
    assert config.db.postgres_docker_start_timeout == 30
    assert config.uvicorn_timeout_keep_alive == 5
    assert config.uvicorn_limit_concurrency is None
    assert config.uvicorn_backlog == 2048


def test_router_paths_single():
    """Test setting single router path."""
    config = FastDomainConfig()
    config.assets.enable = False
    config.router_paths = "src.routes"

    paths = config.get_router_paths()
    assert paths == ["src.routes", "fast_domain.info.api"]


def test_router_paths_multiple():
    """Test setting multiple router paths."""
    config = FastDomainConfig()
    config.assets.enable = False
    config.router_paths = ["src.routes", "myapp.api"]

    paths = config.get_router_paths()
    assert paths == ["src.routes", "myapp.api", "fast_domain.info.api"]


def test_router_paths_comma_separated():
    """Test setting router paths with comma-separated string."""
    config = FastDomainConfig()
    config.assets.enable = False
    config.router_paths = "src.routes, myapp.api, test.routes"

    paths = config.get_router_paths()
    assert paths == ["src.routes", "myapp.api", "test.routes", "fast_domain.info.api"]


def test_add_router_path():
    """Test adding router path."""
    config = FastDomainConfig()
    config.assets.enable = False

    config.add_router_path("src.routes")
    assert config.get_router_paths() == ["src.routes", "fast_domain.info.api"]

    config.add_router_path("myapp.api")
    assert config.get_router_paths() == [
        "src.routes",
        "myapp.api",
        "fast_domain.info.api",
    ]

    # Should not add duplicate
    config.add_router_path("src.routes")
    assert config.get_router_paths() == [
        "src.routes",
        "myapp.api",
        "fast_domain.info.api",
    ]


def test_info_router_is_auto_registered_by_default():
    """Info router should be available by default even without manual router_paths."""
    config = FastDomainConfig()

    paths = config.get_router_paths()

    assert "fast_domain.info.api" in paths


def test_assets_router_is_not_auto_registered_by_default():
    """Assets router should stay disabled until the feature is enabled."""
    config = FastDomainConfig()

    paths = config.get_router_paths()

    assert "fast_domain.assets" not in paths


def test_manual_router_paths_take_priority_over_feature_auto_paths():
    """Manual paths should come first; feature auto paths are appended without duplicates."""
    config = FastDomainConfig()
    config.assets.enable = False
    config.router_paths = ["custom.routes", "fast_domain.info.api"]
    config.auth.enable = True

    paths = config.get_router_paths()

    assert paths == ["custom.routes", "fast_domain.info.api", "fast_domain.auth.api"]


def test_info_router_is_not_added_when_disabled():
    """Info auto registration should respect info.enable flag."""
    config = FastDomainConfig()
    config.assets.enable = False
    config.info.enable = False

    paths = config.get_router_paths()

    assert "fast_domain.info.api" not in paths


def test_assets_router_uses_configured_router_path():
    """Asset router path should be resolved from feature config."""
    config = FastDomainConfig()
    config.assets.enable = True
    config.assets.router_path = "custom.assets.routes"

    paths = config.get_router_paths()

    assert "custom.assets.routes" in paths
    assert "fast_domain.assets" not in paths


def test_upload_paths():
    """Test upload path properties."""
    config = FastDomainConfig()
    config.root_path = str(Path(__file__).parent.parent.parent)
    config.init()

    upload_path = config.files.resolve_upload_path(config.data_path)
    file_upload_path = config.files.resolve_upload_kind_path(config.data_path, "file")
    general_file_path = config.files.resolve_upload_group_path(
        config.data_path,
        upload_kind="file",
        group=config.files.default_group,
    )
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
    assert "files" in general_file_path
    assert "general" in general_file_path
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


def test_uvicorn_tuning_validation():
    config = FastDomainConfig()

    config.set_uvicorn_timeout_keep_alive(0)
    config.set_uvicorn_limit_concurrency(100)
    config.set_uvicorn_backlog(512)

    assert config.uvicorn_timeout_keep_alive == 0
    assert config.uvicorn_limit_concurrency == 100
    assert config.uvicorn_backlog == 512

    config.set_uvicorn_limit_concurrency(None)
    assert config.uvicorn_limit_concurrency is None

    with pytest.raises(
        ValueError,
        match="Uvicorn timeout_keep_alive must be greater than or equal to 0",
    ):
        config.set_uvicorn_timeout_keep_alive(-1)

    with pytest.raises(
        ValueError, match="Uvicorn limit_concurrency must be greater than 0"
    ):
        config.set_uvicorn_limit_concurrency(0)

    with pytest.raises(ValueError, match="Uvicorn backlog must be greater than 0"):
        config.set_uvicorn_backlog(0)


def test_application_exposure_defaults():
    """Docs/OpenAPI and CORS defaults should remain development-friendly."""
    config = FastDomainConfig()

    assert config.docs_url == "/docs"
    assert config.redoc_url == "/redoc"
    assert config.openapi_url == "/openapi.json"
    assert config.cors_allow_origins == [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    assert config.cors_allow_credentials is True


def test_application_exposure_can_be_disabled_for_production():
    """Consumer config hooks can disable public docs/OpenAPI endpoints."""
    config = FastDomainConfig()

    config.docs_url = None
    config.redoc_url = None
    config.openapi_url = None
    config.cors_allow_origins = ["https://example.com"]

    assert config.docs_url is None
    assert config.redoc_url is None
    assert config.openapi_url is None
    assert config.cors_allow_origins == ["https://example.com"]


# ---------------------------------------------------------------------------
# get_task_packages() tests (Issue #037-B)
# ---------------------------------------------------------------------------


def test_get_task_packages_returns_empty_when_nothing_configured():
    """Nothing enabled and no manual packages → empty list."""
    config = FastDomainConfig()
    config.tasks.enable = False
    config.tasks.task_packages = None
    config.arq.enable = False
    config.assets.enable = False
    config.info.enable = False
    config.auth.enable = False

    result = config.get_task_packages()
    assert result == []


def test_get_task_packages_manual_package_takes_priority():
    """Manual task_packages appear first, feature auto-additions come after."""
    config = FastDomainConfig()
    config.tasks.enable = True
    config.tasks.task_packages = ["myapp.tasks"]
    config.arq.enable = False
    config.assets.enable = False
    config.info.enable = False
    config.auth.enable = False

    result = config.get_task_packages()
    assert result[0] == "myapp.tasks"


def test_get_task_packages_does_not_include_assets_tasks_by_default():
    """Assets task package should stay disabled until the feature is enabled."""
    config = FastDomainConfig()
    config.tasks.enable = False
    config.tasks.task_packages = None
    config.arq.enable = False
    config.info.enable = False
    config.auth.enable = False

    result = config.get_task_packages()
    assert result == []


def test_get_task_packages_includes_assets_tasks_when_enabled():
    """assets.enable=True → assets.task_packages is auto-appended."""
    config = FastDomainConfig()
    config.tasks.enable = True
    config.tasks.task_packages = None
    config.arq.enable = False
    config.assets.enable = True
    config.info.enable = False
    config.auth.enable = False

    result = config.get_task_packages()
    assert "fast_domain.assets.tasks" in result


def test_get_task_packages_includes_auth_tasks_when_enabled():
    """auth.enable=True -> fast_domain.auth.tasks is auto-appended."""
    config = FastDomainConfig()
    config.tasks.enable = False
    config.tasks.task_packages = None
    config.arq.enable = False
    config.assets.enable = False
    config.info.enable = False
    config.auth.enable = True

    result = config.get_task_packages()
    assert "fast_domain.auth.tasks" in result


def test_get_task_packages_includes_arq_tasks_when_enabled():
    """arq.enable=True → fast_domain.arq.tasks is auto-appended."""
    config = FastDomainConfig()
    config.tasks.task_packages = None
    config.arq.enable = True
    config.assets.enable = False
    config.info.enable = False
    config.auth.enable = False

    result = config.get_task_packages()
    assert "fast_domain.arq.tasks" in result


def test_get_task_packages_includes_info_tasks_when_enabled():
    """info.enable=True → fast_domain.info.tasks is auto-appended."""
    config = FastDomainConfig()
    config.tasks.task_packages = None
    config.arq.enable = False
    config.assets.enable = False
    config.info.enable = True
    config.auth.enable = False

    result = config.get_task_packages()
    assert "fast_domain.info.tasks" in result


def test_get_task_packages_deduplicates():
    """If a package appears in both manual and auto, it is not duplicated."""
    config = FastDomainConfig()
    config.tasks.enable = True
    config.tasks.task_packages = ["fast_domain.assets.tasks"]
    config.arq.enable = False
    config.assets.enable = True
    config.info.enable = False
    config.auth.enable = False

    result = config.get_task_packages()
    assert result.count("fast_domain.assets.tasks") == 1


def test_get_task_packages_assets_custom_path_is_respected():
    """config.assets.task_packages override is reflected in get_task_packages()."""
    config = FastDomainConfig()
    config.tasks.task_packages = None
    config.arq.enable = False
    config.assets.enable = True
    config.assets.task_packages = "myapp.assets.tasks"
    config.info.enable = False
    config.auth.enable = False

    result = config.get_task_packages()
    assert "myapp.assets.tasks" in result
    assert "fast_domain.assets.tasks" not in result


def test_get_arq_definition_packages_uses_feature_declared_packages():
    config = FastDomainConfig()
    config.tasks.enable = True
    config.tasks.task_packages = ["myapp.tasks"]
    config.arq.enable = False
    config.assets.enable = True
    config.info.enable = False
    config.auth.enable = False

    result = config.get_arq_definition_packages()

    assert "fast_domain.assets.arq.arq_defs" in result
    assert "myapp.tasks.arq_defs" not in result


def test_get_arq_definition_packages_uses_assets_override():
    config = FastDomainConfig()
    config.assets.enable = True
    config.assets.arq_definition_packages = "myapp.assets.arq_defs"
    config.info.enable = False
    config.auth.enable = False
    config.tasks.enable = False
    config.arq.enable = False

    result = config.get_arq_definition_packages()

    assert result == ["myapp.assets.arq_defs"]


def test_get_arq_definition_packages_manual_packages_take_priority():
    config = FastDomainConfig()
    config.tasks.enable = True
    config.tasks.task_packages = ["myapp.tasks"]
    config.assets.enable = True
    config.arq.definition_packages = ["custom.arq_defs"]

    result = config.get_arq_definition_packages()

    assert result[0] == "custom.arq_defs"
    assert "fast_domain.assets.arq.arq_defs" in result


def test_get_arq_task_packages_tracks_task_packages():
    config = FastDomainConfig()
    config.tasks.enable = True
    config.tasks.task_packages = ["myapp.tasks"]
    config.assets.enable = True
    config.auth.enable = False
    config.info.enable = False
    config.arq.enable = False

    result = config.get_arq_task_packages()

    assert "myapp.tasks" in result
    assert "fast_domain.assets.tasks" in result


# ---------------------------------------------------------------------------
# get_model_locations() tests (Issue #037-C)
# ---------------------------------------------------------------------------


def test_get_model_locations_returns_manual_only_when_features_disabled():
    config = FastDomainConfig()
    config.model_locations = ["myapp.models"]
    config.auth.enable = False
    config.tasks.enable = False
    config.arq.enable = False
    config.assets.enable = False
    config.info.enable = False

    result = config.get_model_locations()
    assert result == ["myapp.models"]


def test_get_model_locations_includes_auth_and_invoke_when_enabled():
    config = FastDomainConfig()
    config.model_locations = []
    config.auth.enable = True
    config.tasks.enable = True
    config.arq.enable = False
    config.assets.enable = False
    config.info.enable = False

    result = config.get_model_locations()
    assert "fast_domain.auth" in result
    assert "fast_domain.invoke" in result


def test_get_model_locations_does_not_include_assets_by_default():
    config = FastDomainConfig()
    config.model_locations = []
    config.auth.enable = False
    config.tasks.enable = False
    config.arq.enable = False
    config.info.enable = False

    result = config.get_model_locations()
    assert "fast_domain.assets" not in result


def test_get_model_locations_uses_assets_custom_model_location():
    config = FastDomainConfig()
    config.model_locations = []
    config.auth.enable = False
    config.tasks.enable = False
    config.arq.enable = False
    config.assets.enable = True
    config.assets.model_location = "myapp.assets.models"
    config.info.enable = False

    result = config.get_model_locations()
    assert "myapp.assets.models" in result
    assert "fast_domain.assets" not in result


def test_get_model_locations_deduplicates_manual_and_feature_locations():
    config = FastDomainConfig()
    config.model_locations = ["fast_domain.auth"]
    config.auth.enable = True
    config.tasks.enable = False
    config.arq.enable = False
    config.assets.enable = False
    config.info.enable = False

    result = config.get_model_locations()
    assert result.count("fast_domain.auth") == 1


@pytest.mark.parametrize(
    (
        "manual_values",
        "feature_enabled",
        "declarations",
        "dynamic_value",
        "expected",
    ),
    [
        (
            "manual.path, dynamic.path",
            True,
            (
                FeatureDeclaration(
                    name="test",
                    enabled_attr="assets.enable",
                    router_path="static.path",
                    router_path_attr="assets.router_path",
                ),
            ),
            "dynamic.path",
            ["manual.path", "dynamic.path"],
        ),
        (
            ["manual.path", "manual.path"],
            True,
            (
                FeatureDeclaration(
                    name="test",
                    enabled_attr="assets.enable",
                    router_path="static.path",
                ),
            ),
            None,
            ["manual.path", "static.path"],
        ),
        (
            ["manual.path"],
            False,
            (
                FeatureDeclaration(
                    name="test",
                    enabled_attr="assets.enable",
                    router_path="static.path",
                ),
            ),
            None,
            ["manual.path"],
        ),
        (["manual.path"], True, (), None, ["manual.path"]),
    ],
)
def test_resolve_feature_paths_handles_declaration_edge_cases(
    monkeypatch,
    manual_values,
    feature_enabled,
    declarations,
    dynamic_value,
    expected,
):
    config = FastDomainConfig()
    config.assets.enable = feature_enabled
    config.assets.router_path = dynamic_value
    monkeypatch.setattr(config_module, "DEFAULT_FEATURE_DECLARATIONS", declarations)

    assert config._resolve_feature_paths(
        manual_values,
        static_field="router_path",
        dynamic_field="router_path_attr",
    ) == expected


@pytest.mark.parametrize(
    ("resolver", "static_field", "dynamic_field"),
    [
        (
            lambda config: config.get_router_paths(),
            "router_path",
            "router_path_attr",
        ),
        (
            lambda config: config.get_task_packages(),
            "task_packages",
            "task_packages_attr",
        ),
        (
            lambda config: config.get_model_locations(),
            "model_locations",
            "model_locations_attr",
        ),
        (
            lambda config: config.get_arq_definition_packages(),
            "arq_definition_packages",
            "arq_definition_packages_attr",
        ),
    ],
)
def test_public_feature_resolvers_delegate_to_shared_resolver(
    monkeypatch,
    resolver,
    static_field,
    dynamic_field,
):
    config = FastDomainConfig()
    calls = []

    def resolve(manual_values, *, static_field, dynamic_field):
        calls.append((manual_values, static_field, dynamic_field))
        return ["resolved.path"]

    monkeypatch.setattr(config, "_resolve_feature_paths", resolve)

    assert resolver(config) == ["resolved.path"]
    assert calls[0][1:] == (static_field, dynamic_field)
