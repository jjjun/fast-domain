from __future__ import annotations

from pathlib import Path


def test_hook_config_runtime_check_for_repom_uses_sqlite() -> None:
    from fast_domain.config_hook import hook_config_runtime_check
    from repom.config import RepomConfig

    config = hook_config_runtime_check(RepomConfig())

    assert config.db_type == "sqlite"
    assert config.pgadmin.container.enabled is False
    assert config.db_name == "fast_domain"


def test_hook_config_runtime_check_for_fast_domain_disables_arq_autostart() -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config_runtime_check

    config = hook_config_runtime_check(FastDomainConfig())

    assert config.assets.enable is True
    assert config.tasks.enable is False
    assert config.arq.enable is False
    assert config.arq.redis_docker_auto_start is False
    assert config.arq.cron_enabled is False
    assert "fast_domain.assets" in config.model_locations


def test_get_config_from_hook_raises_on_missing_function(monkeypatch) -> None:
    from fast_domain._.config_hook import Config, ConfigHookLoadError, get_config_from_hook

    monkeypatch.setenv("CONFIG_HOOK", "fast_domain.config_hook:not_found")

    try:
        get_config_from_hook(Config(root_path=str(Path.cwd())))
    except ConfigHookLoadError as exc:
        assert "not_found" in str(exc)
        assert "CONFIG_HOOK='fast_domain.config_hook:not_found'" in str(exc)
    else:
        raise AssertionError("Expected ConfigHookLoadError")
