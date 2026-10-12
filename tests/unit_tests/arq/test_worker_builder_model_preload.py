import os

import pytest
from basekit.discovery import DiscoveryFailure

from fast_domain.arq.worker_builder import build_worker_settings
from fast_domain.config import config
from fast_domain.discovery import DiscoveryStrictError


def test_build_worker_settings_preloads_models_before_importing_task_package(monkeypatch):
    monkeypatch.delenv("FAST_DOMAIN_TEST_ARQ_MODELS_LOADED", raising=False)

    def fake_load_models(*, context: str) -> None:
        assert context == "arq_worker"
        os.environ["FAST_DOMAIN_TEST_ARQ_MODELS_LOADED"] = "1"

    monkeypatch.setattr("repom.utility.load_models", fake_load_models)

    worker_settings = build_worker_settings(
        ["tests.fixtures.arq_model_preload_pkg.tasks.arq_defs"]
    )

    assert [function.name for function in worker_settings.functions] == ["sample_job"]


def test_build_worker_settings_raises_strict_model_discovery_failure(monkeypatch):
    failure = DiscoveryFailure(
        target="myapp.models.broken",
        target_type="module",
        exception_type="ImportError",
        message="model import failed",
    )
    monkeypatch.setattr(config, "discovery_strict", True)
    monkeypatch.setattr(
        "repom.utility.load_models",
        lambda **_kwargs: [failure],
    )

    with pytest.raises(DiscoveryStrictError, match="myapp.models.broken"):
        build_worker_settings(module_names=[], task_package_names=[])


def test_build_worker_settings_raises_strict_task_package_failure(
    tmp_path, monkeypatch
):
    package_dir = tmp_path / "strict_worker_tasks"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("", encoding="utf-8")
    (package_dir / "broken.py").write_text(
        "raise ImportError('broken worker task package')\n",
        encoding="utf-8",
    )

    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(config, "discovery_strict", True)
    monkeypatch.setattr(
        config,
        "allowed_package_prefixes",
        config.allowed_package_prefixes | {package_dir.name},
    )
    monkeypatch.setattr(
        "fast_domain.arq.worker_builder._ensure_models_loaded_for_arq_worker",
        lambda: [],
    )

    with pytest.raises(
        DiscoveryStrictError,
        match="broken worker task package",
    ) as exc_info:
        build_worker_settings(module_names=[], task_package_names=[package_dir.name])

    assert any(
        failure.target == f"{package_dir.name}.broken"
        for failure in exc_info.value.failures
    )
