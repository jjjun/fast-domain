from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Set

from fast_domain._.config_hook import Config, get_config_from_hook
from fast_domain.arq.config import ArqConfig
from fast_domain.assets.config import AssetConfig
from fast_domain.auth.config import AuthConfig
from fast_domain.files.config import FileConfig
from fast_domain.invoke.config import TaskConfig


@dataclass
class FastDomainConfig(Config):
    package_name: str = field(default="fast_domain", init=False)

    router_paths: str | list[str] | None = field(default=None)
    lifecycle_hooks: list[str] = field(default_factory=list)
    auth: AuthConfig = field(default_factory=AuthConfig)
    arq: ArqConfig = field(default_factory=ArqConfig)
    tasks: TaskConfig = field(default_factory=TaskConfig)
    assets: AssetConfig = field(default_factory=AssetConfig)
    files: FileConfig = field(default_factory=FileConfig)

    model_locations: List[str] = field(default_factory=list, init=False, repr=False)
    model_excluded_dirs: Set[str] = field(default_factory=set, init=False, repr=False)
    allowed_package_prefixes: Set[str] = field(
        default_factory=lambda: {"fast_domain."},
        init=False,
        repr=False,
    )
    model_import_strict: bool = field(default=False, init=False, repr=False)

    _server_port: int = field(default=8110)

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

    def get_router_paths(self) -> list[str]:
        paths = []

        if self.router_paths:
            if isinstance(self.router_paths, str):
                if "," in self.router_paths:
                    paths = [s.strip() for s in self.router_paths.split(",") if s.strip()]
                else:
                    paths = [self.router_paths]
            else:
                paths = list(self.router_paths)

        if self.auth.enable:
            auth_router = "fast_domain.auth"
            if auth_router not in paths:
                paths.append(auth_router)

        if self.tasks.enable:
            invoke_router = "fast_domain.invoke"
            if invoke_router not in paths:
                paths.append(invoke_router)

        if self.assets.enable and self.assets.router_path not in paths:
            paths.append(self.assets.router_path)

        return paths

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
