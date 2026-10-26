from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Set

from basekit.config_hook import Config, get_config_from_hook
from basekit.discovery import normalize_paths

from fast_domain.ai.config import AiConfig
from fast_domain.arq.config import ArqConfig
from fast_domain.assets.config import AssetConfig
from fast_domain.auth.config import AuthConfig
from fast_domain.db.config import DatabaseConfig
from fast_domain.egress.config import KNOWN_EGRESS_PROFILES, EgressConfig, EgressProfile
from fast_domain.errorlog.config import ErrorLogConfig
from fast_domain.feature_registry import (
    DEFAULT_FEATURE_DECLARATIONS,
    FeatureDeclaration,
)
from fast_domain.files.config import FileConfig
from fast_domain.info.config import InfoConfig
from fast_domain.invoke.config import TaskConfig
from fast_domain.security_check.config import SecurityCheckConfig

logger = logging.getLogger(__name__)


@dataclass
class FastDomainConfig(Config):
    package_name: str = field(default="fast_domain", init=False)

    router_paths: str | list[str] | None = field(default=None)
    lifecycle_hooks: list[str] = field(default_factory=list)
    auth: AuthConfig = field(default_factory=AuthConfig)
    arq: ArqConfig = field(default_factory=ArqConfig)
    db: DatabaseConfig = field(default_factory=DatabaseConfig)
    tasks: TaskConfig = field(default_factory=TaskConfig)
    assets: AssetConfig = field(default_factory=AssetConfig)
    files: FileConfig = field(default_factory=FileConfig)
    info: InfoConfig = field(default_factory=InfoConfig)
    ai: AiConfig = field(default_factory=AiConfig)
    errorlog: ErrorLogConfig = field(default_factory=ErrorLogConfig)
    security_check: SecurityCheckConfig = field(default_factory=SecurityCheckConfig)
    egress: EgressConfig = field(default_factory=EgressConfig)

    docs_url: str | None = field(default="/docs")
    redoc_url: str | None = field(default="/redoc")
    openapi_url: str | None = field(default="/openapi.json")
    cors_allow_origins: list[str] = field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ]
    )
    cors_allow_credentials: bool = field(default=True)
    cors_allow_methods: list[str] = field(
        default_factory=lambda: ["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"]
    )
    cors_allow_headers: list[str] = field(default_factory=lambda: ["*"])
    cors_expose_headers: list[str] = field(default_factory=lambda: ["*"])

    model_locations: List[str] = field(default_factory=list, init=False, repr=False)
    model_excluded_dirs: Set[str] = field(default_factory=set, init=False, repr=False)
    discovery_strict: bool = field(default=False)
    allowed_package_prefixes: Set[str] = field(
        default_factory=lambda: {"fast_domain."},
        init=False,
        repr=False,
    )

    _server_port: int = field(default=8110)
    uvicorn_timeout_keep_alive: int = field(default=5)
    uvicorn_limit_concurrency: int | None = field(default=None)
    uvicorn_backlog: int = field(default=2048)
    uvicorn_forwarded_allow_ips: str | None = field(default=None)

    def init(self) -> None:
        super().init()
        assets_profile = self.egress.profiles.get("assets", EgressProfile())
        assets_profile = EgressProfile(
            proxy_url=assets_profile.proxy_url,
            proxy_required=(
                self.assets.external_fetch_proxy_required or assets_profile.proxy_required
            ),
        )
        self.egress.profiles["assets"] = assets_profile
        self.assets.external_fetch_proxy_required = assets_profile.proxy_required
        for name in self.egress.profiles:
            if name not in KNOWN_EGRESS_PROFILES:
                raise RuntimeError(f"unknown egress profile: {name}")
        if self.auto_create_dirs:
            self._ensure_path_exists(
                [
                    self.files.resolve_upload_path(self.data_path),
                    self.files.resolve_upload_kind_path(self.data_path, "file"),
                    self.files.resolve_upload_kind_path(self.data_path, "asset"),
                    self.files.resolve_upload_group_path(
                        self.data_path,
                        upload_kind="file",
                        group=self.files.default_group,
                    ),
                    self.files.resolve_upload_group_path(
                        self.data_path,
                        upload_kind="asset",
                        group=self.files.default_group,
                    ),
                    self.files.resolve_upload_group_path(
                        self.data_path,
                        upload_kind="asset",
                        group="youtube",
                    ),
                ]
            )

    def validate_http_security(self) -> None:
        """Ensure HTTP features with privileged operations have working auth."""
        self.auth.validate_production_safety(exec_env=self.exec_env)
        sensitive_features = {
            "AI MCP": self.ai.enable,
            "task administration": self.tasks.enable,
            "error-log tools": self.errorlog.enable,
            "runtime information": self.info.enable,
        }
        enabled_features = [name for name, enabled in sensitive_features.items() if enabled]
        if enabled_features and not self.auth.enable:
            features = ", ".join(enabled_features)
            raise RuntimeError(
                f"Authentication must be enabled for {features}. Set config.auth.enable = True "
                "and configure JWT secret material and an authentication transport."
            )
        if self.errorlog.enable and self.errorlog.persist_synchronously:
            message = (
                "config.errorlog.persist_synchronously writes every captured error "
                "on the request path and is only for tests "
                "(fast_domain.testing.synchronous_errorlog_capture)."
            )
            if self.auth.is_production_env(self.exec_env):
                raise RuntimeError(f"{message} Set it to False in production.")
            # exec_env=test is where the flag belongs; warn everywhere else.
            if (self.exec_env or "").strip().lower() != "test":
                logger.warning("%s Do not set it in deployments.", message)

    @property
    def server_port(self) -> Optional[str]:
        return self._get_or_default(
            "_server_port",
            str(self._server_port) if self._server_port else None,
        )

    @server_port.setter
    def server_port(self, value: Optional[int]):
        try:
            candidate = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Server port must be an integer") from exc

        if not (0 < candidate < 65536):
            raise ValueError("Server port must be between 1 and 65535")

        self._server_port = value

    def set_uvicorn_timeout_keep_alive(self, value: int) -> None:
        self.uvicorn_timeout_keep_alive = self._validate_non_negative_int(
            value,
            "Uvicorn timeout_keep_alive",
        )

    def set_uvicorn_limit_concurrency(self, value: int | None) -> None:
        if value is None:
            self.uvicorn_limit_concurrency = None
            return
        self.uvicorn_limit_concurrency = self._validate_positive_int(
            value,
            "Uvicorn limit_concurrency",
        )

    def set_uvicorn_backlog(self, value: int) -> None:
        self.uvicorn_backlog = self._validate_positive_int(value, "Uvicorn backlog")

    @staticmethod
    def _validate_positive_int(value: int, label: str) -> int:
        try:
            candidate = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label} must be an integer") from exc

        if candidate <= 0:
            raise ValueError(f"{label} must be greater than 0")
        return candidate

    @staticmethod
    def _validate_non_negative_int(value: int, label: str) -> int:
        try:
            candidate = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label} must be an integer") from exc

        if candidate < 0:
            raise ValueError(f"{label} must be greater than or equal to 0")
        return candidate

    def get_router_paths(self) -> list[str]:
        return self._resolve_feature_paths(
            self.router_paths,
            static_field="router_path",
            dynamic_field="router_path_attr",
        )

    def get_task_packages(self) -> list[str]:
        return self._resolve_feature_paths(
            self.tasks.get_task_packages(),
            static_field="task_packages",
            dynamic_field="task_packages_attr",
        )

    def get_model_locations(self) -> list[str]:
        return self._resolve_feature_paths(
            self.model_locations,
            static_field="model_locations",
            dynamic_field="model_locations_attr",
        )

    def get_arq_definition_packages(self) -> list[str]:
        return self._resolve_feature_paths(
            self.arq.definition_packages,
            static_field="arq_definition_packages",
            dynamic_field="arq_definition_packages_attr",
        )

    def get_arq_task_packages(self) -> list[str]:
        """Return invoke task packages that should be scanned for `arq_cron`.

        Current worker behavior intentionally couples arq cron auto-registration
        to the resolved invoke task packages. This preserves the UX where
        `@task(..., arq_cron=...)` on a normal task package becomes visible to
        the default worker without separate package configuration.
        """
        return self.get_task_packages()

    def _is_feature_enabled(self, declaration: FeatureDeclaration) -> bool:
        return bool(self._resolve_attr_path(declaration.enabled_attr))

    def _resolve_feature_paths(
        self,
        manual_values: str | list[str] | None,
        *,
        static_field: str,
        dynamic_field: str,
    ) -> list[str]:
        paths: list[str] = []

        def add_paths(values: str | list[str] | tuple[str, ...] | None) -> None:
            for value in normalize_paths(values):
                if value not in paths:
                    paths.append(value)

        add_paths(manual_values)

        for declaration in DEFAULT_FEATURE_DECLARATIONS:
            if not self._is_feature_enabled(declaration):
                continue

            dynamic_attr = getattr(declaration, dynamic_field)
            if dynamic_attr:
                add_paths(self._resolve_attr_path(dynamic_attr))
            else:
                add_paths(getattr(declaration, static_field))

        return paths

    def _resolve_attr_path(self, attr_path: str):
        current = self
        for part in attr_path.split("."):
            current = getattr(current, part, None)
            if current is None:
                return None
        return current

    def add_router_path(self, path: str) -> None:
        if not self.router_paths:
            self.router_paths = [path]
            return

        if isinstance(self.router_paths, str):
            if "," in self.router_paths:
                self.router_paths = [s.strip() for s in self.router_paths.split(",")]
            else:
                self.router_paths = [self.router_paths]

        if path not in self.router_paths:
            self.router_paths.append(path)


config = FastDomainConfig()

config.root_path = str(Path(__file__).parent.parent.parent)
config = get_config_from_hook(config)
config.init()
