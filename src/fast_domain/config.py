from __future__ import annotations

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
from fast_domain.errorlog.config import ErrorLogConfig
from fast_domain.feature_registry import (
    DEFAULT_FEATURE_DECLARATIONS,
    FeatureDeclaration,
)
from fast_domain.files.config import FileConfig
from fast_domain.info.config import InfoConfig
from fast_domain.invoke.config import TaskConfig
from fast_domain.security_check.config import SecurityCheckConfig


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
    allowed_package_prefixes: Set[str] = field(
        default_factory=lambda: {"fast_domain."},
        init=False,
        repr=False,
    )
    model_import_strict: bool = field(default=False, init=False, repr=False)

    _server_port: int = field(default=8110)
    uvicorn_timeout_keep_alive: int = field(default=5)
    uvicorn_limit_concurrency: int | None = field(default=None)
    uvicorn_backlog: int = field(default=2048)

    def init(self) -> None:
        super().init()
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
        paths: list[str] = []

        if self.router_paths:
            if isinstance(self.router_paths, str):
                if "," in self.router_paths:
                    paths = [
                        s.strip() for s in self.router_paths.split(",") if s.strip()
                    ]
                else:
                    paths = [self.router_paths]
            else:
                paths = list(self.router_paths)

        for declaration in DEFAULT_FEATURE_DECLARATIONS:
            if not self._is_feature_enabled(declaration):
                continue

            router_path = self._resolve_declaration_router_path(declaration)
            if router_path and router_path not in paths:
                paths.append(router_path)

        return paths

    def get_task_packages(self) -> list[str]:
        packages: list[str] = list(self.tasks.get_task_packages())

        for declaration in DEFAULT_FEATURE_DECLARATIONS:
            if not self._is_feature_enabled(declaration):
                continue

            feature_packages: list[str] = []
            if declaration.task_packages_attr:
                raw = self._resolve_attr_path(declaration.task_packages_attr)
                feature_packages = normalize_paths(raw)
            elif declaration.task_packages:
                feature_packages = list(declaration.task_packages)

            for pkg in feature_packages:
                if pkg not in packages:
                    packages.append(pkg)

        return packages

    def get_model_locations(self) -> list[str]:
        locations: list[str] = list(normalize_paths(self.model_locations))

        for declaration in DEFAULT_FEATURE_DECLARATIONS:
            if not self._is_feature_enabled(declaration):
                continue

            feature_locations: list[str] = []
            if declaration.model_locations_attr:
                raw = self._resolve_attr_path(declaration.model_locations_attr)
                feature_locations = normalize_paths(raw)
            elif declaration.model_locations:
                feature_locations = list(declaration.model_locations)

            for location in feature_locations:
                if location not in locations:
                    locations.append(location)

        return locations

    def get_arq_definition_packages(self) -> list[str]:
        packages: list[str] = []

        manual_packages = normalize_paths(self.arq.definition_packages)
        for package in manual_packages:
            if package not in packages:
                packages.append(package)

        for declaration in DEFAULT_FEATURE_DECLARATIONS:
            if not self._is_feature_enabled(declaration):
                continue

            feature_packages: list[str] = []
            if declaration.arq_definition_packages_attr:
                raw = self._resolve_attr_path(declaration.arq_definition_packages_attr)
                feature_packages = normalize_paths(raw)
            elif declaration.arq_definition_packages:
                feature_packages = list(declaration.arq_definition_packages)

            for package in feature_packages:
                if package not in packages:
                    packages.append(package)

        return packages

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

    def _resolve_declaration_router_path(
        self, declaration: FeatureDeclaration
    ) -> str | None:
        if declaration.router_path_attr:
            resolved = self._resolve_attr_path(declaration.router_path_attr)
            if isinstance(resolved, str) and resolved:
                return resolved
            return None

        return declaration.router_path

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
