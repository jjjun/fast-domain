"""Shared feature declarations for config-driven auto registration."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FeatureDeclaration:
    """Minimal declaration used by router/task/model auto-resolution phases."""

    name: str
    enabled_attr: str
    router_path: str | None = None
    router_path_attr: str | None = None
    task_packages: tuple[str, ...] = field(default_factory=tuple)
    task_packages_attr: str | None = None
    arq_definition_packages: tuple[str, ...] = field(default_factory=tuple)
    arq_definition_packages_attr: str | None = None
    model_locations: tuple[str, ...] = field(default_factory=tuple)
    model_locations_attr: str | None = None


DEFAULT_FEATURE_DECLARATIONS: tuple[FeatureDeclaration, ...] = (
    FeatureDeclaration(
        name="auth",
        enabled_attr="auth.enable",
        router_path="fast_domain.auth.api",
        task_packages=("fast_domain.auth.tasks",),
        model_locations=("fast_domain.auth",),
    ),
    FeatureDeclaration(
        name="tasks",
        enabled_attr="tasks.enable",
        router_path="fast_domain.invoke.api",
        task_packages=("fast_domain.tasks", "fast_domain.invoke.tasks"),
        model_locations=("fast_domain.invoke",),
    ),
    FeatureDeclaration(
        name="arq",
        enabled_attr="arq.enable",
        task_packages=("fast_domain.arq.tasks",),
    ),
    FeatureDeclaration(
        name="assets",
        enabled_attr="assets.enable",
        router_path_attr="assets.router_path",
        task_packages_attr="assets.task_packages",
        arq_definition_packages_attr="assets.arq_definition_packages",
        model_locations_attr="assets.model_location",
    ),
    FeatureDeclaration(
        name="info",
        enabled_attr="info.enable",
        router_path_attr="info.router_path",
        task_packages=("fast_domain.info.tasks",),
    ),
    FeatureDeclaration(
        name="ai",
        enabled_attr="ai.enable",
        router_path_attr="ai.router_path",
        task_packages=("fast_domain.ai.tasks",),
    ),
    FeatureDeclaration(
        name="errorlog",
        enabled_attr="errorlog.enable",
        router_path_attr="errorlog.router_path",
        task_packages=("fast_domain.errorlog.tasks",),
        model_locations=("fast_domain.errorlog",),
    ),
)
