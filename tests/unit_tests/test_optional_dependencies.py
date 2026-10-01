"""Tests for optional installation extra validation."""

from types import SimpleNamespace

import pytest

from fast_domain.optional_dependencies import (
    MissingOptionalDependencyError,
    require_extra,
    validate_enabled_extras,
)


def test_require_extra_names_the_exact_install_command(monkeypatch):
    monkeypatch.setattr(
        "fast_domain.optional_dependencies.find_spec", lambda _: None
    )

    with pytest.raises(
        MissingOptionalDependencyError,
        match=r"pip install fast-domain\[screenshots\]",
    ):
        require_extra("screenshots")


def test_disabled_features_do_not_require_optional_extras(monkeypatch):
    config = SimpleNamespace(
        auth=SimpleNamespace(enable=False),
        info=SimpleNamespace(enable=False),
        arq=SimpleNamespace(enable=False),
        assets=SimpleNamespace(
            enable=False,
            screenshot_enabled=False,
            youtube_download_enabled=False,
        ),
        ai=SimpleNamespace(enable=False),
        errorlog=SimpleNamespace(enable=False),
        tasks=SimpleNamespace(enable=False),
    )
    monkeypatch.setattr(
        "fast_domain.optional_dependencies.require_extra",
        lambda extra: pytest.fail(f"unexpected extra validation: {extra}"),
    )

    validate_enabled_extras(config)


def test_enabled_screenshots_require_the_screenshots_extra(monkeypatch):
    config = SimpleNamespace(
        auth=SimpleNamespace(enable=False),
        info=SimpleNamespace(enable=False),
        arq=SimpleNamespace(enable=False),
        assets=SimpleNamespace(
            enable=True,
            screenshot_enabled=True,
            youtube_download_enabled=False,
        ),
        ai=SimpleNamespace(enable=False),
        errorlog=SimpleNamespace(enable=False),
        tasks=SimpleNamespace(enable=False),
    )
    required_extras = []
    monkeypatch.setattr(
        "fast_domain.optional_dependencies.require_extra", required_extras.append
    )
    monkeypatch.setattr(
        "fast_domain.optional_dependencies._validate_database_extras", lambda: None
    )

    validate_enabled_extras(config)

    assert required_extras == ["assets", "screenshots"]


def test_enabled_info_requires_auth_extra(monkeypatch):
    config = SimpleNamespace(
        auth=SimpleNamespace(enable=False),
        info=SimpleNamespace(enable=True),
        arq=SimpleNamespace(enable=False),
        assets=SimpleNamespace(
            enable=False,
            screenshot_enabled=False,
            youtube_download_enabled=False,
        ),
        ai=SimpleNamespace(enable=False),
        errorlog=SimpleNamespace(enable=False),
        tasks=SimpleNamespace(enable=False),
    )
    monkeypatch.setattr(
        "fast_domain.optional_dependencies._module_is_available", lambda _: False
    )

    with pytest.raises(
        MissingOptionalDependencyError,
        match=r"pip install fast-domain\[auth\]",
    ):
        validate_enabled_extras(config)
