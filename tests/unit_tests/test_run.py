"""Unit tests for the uvicorn entry point."""


def test_main_enables_reload_only_in_development(monkeypatch):
    from fast_domain import run as run_module

    calls = {}

    def fake_run(app_path, **kwargs):
        calls["app_path"] = app_path
        calls.update(kwargs)

    monkeypatch.setattr(run_module.default_config, "exec_env", "dev")
    monkeypatch.setattr(run_module.default_config, "uvicorn_timeout_keep_alive", 3)
    monkeypatch.setattr(run_module.default_config, "uvicorn_limit_concurrency", 64)
    monkeypatch.setattr(run_module.default_config, "uvicorn_backlog", 128)
    monkeypatch.setattr(run_module, "_get_reload_dirs", lambda: ["src"])
    monkeypatch.setattr(run_module.uvicorn, "run", fake_run)

    run_module.main()

    assert calls["app_path"] == "fast_domain:app"
    assert calls["reload"] is True
    assert calls["reload_dirs"] == ["src"]
    assert calls["timeout_graceful_shutdown"] == 5
    assert calls["timeout_keep_alive"] == 3
    assert calls["limit_concurrency"] == 64
    assert calls["backlog"] == 128


def test_main_disables_reload_outside_development(monkeypatch):
    from fast_domain import run as run_module

    calls = {}

    def fake_run(app_path, **kwargs):
        calls["app_path"] = app_path
        calls.update(kwargs)

    monkeypatch.setattr(run_module.default_config, "exec_env", "prod")
    monkeypatch.setattr(run_module, "_get_reload_dirs", lambda: ["src"])
    monkeypatch.setattr(run_module.uvicorn, "run", fake_run)

    run_module.main()

    assert calls["app_path"] == "fast_domain:app"
    assert calls["reload"] is False
    assert calls["reload_dirs"] is None
    assert calls["timeout_graceful_shutdown"] == 5
    assert (
        calls["timeout_keep_alive"]
        == run_module.default_config.uvicorn_timeout_keep_alive
    )
    assert (
        calls["limit_concurrency"]
        == run_module.default_config.uvicorn_limit_concurrency
    )
    assert calls["backlog"] == run_module.default_config.uvicorn_backlog


def test_main_disables_reload_when_requested_by_environment(monkeypatch):
    from fast_domain import run as run_module

    calls = {}

    monkeypatch.setattr(run_module.default_config, "exec_env", "dev")
    monkeypatch.setenv("FAST_DOMAIN_DISABLE_RELOAD", "1")
    monkeypatch.setattr(
        run_module.uvicorn,
        "run",
        lambda _app_path, **kwargs: calls.update(kwargs),
    )

    run_module.main()

    assert calls["reload"] is False
    assert calls["reload_dirs"] is None
