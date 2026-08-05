"""Unit tests for fast-domain logging configuration."""

import ast
import logging
from pathlib import Path

import basekit.logging as basekit_logging
import pytest

import fast_domain
from fast_domain.config import FastDomainConfig


@pytest.mark.parametrize(
    ("exec_env", "log_level", "expected_level"),
    [
        ("prod", None, logging.INFO),
        ("dev", None, logging.DEBUG),
        ("prod", "DEBUG", logging.DEBUG),
        ("dev", "WARNING", logging.WARNING),
    ],
)
def test_log_level_uses_environment_override(monkeypatch, exec_env, log_level, expected_level):
    if log_level is None:
        monkeypatch.delenv("LOG_LEVEL", raising=False)
    else:
        monkeypatch.setenv("LOG_LEVEL", log_level)

    config = FastDomainConfig(exec_env=exec_env)

    assert config.log_level == expected_level


@pytest.mark.parametrize(
    ("exec_env", "log_level", "debug_is_written"),
    [
        ("prod", None, False),
        ("dev", None, True),
        ("prod", "DEBUG", True),
    ],
)
def test_fast_domain_logger_applies_configured_level(
    monkeypatch, tmp_path, exec_env, log_level, debug_is_written
):
    if log_level is None:
        monkeypatch.delenv("LOG_LEVEL", raising=False)
    else:
        monkeypatch.setenv("LOG_LEVEL", log_level)

    config = FastDomainConfig(root_path=str(tmp_path), exec_env=exec_env)
    config.init()
    package_logger = logging.getLogger("fast_domain")
    original_handlers = package_logger.handlers[:]
    original_level = package_logger.level
    was_configured = "fast_domain" in basekit_logging._configured_logger_names

    for handler in original_handlers:
        package_logger.removeHandler(handler)
    basekit_logging._configured_logger_names.discard("fast_domain")
    monkeypatch.setattr(fast_domain, "_get_config", lambda: config)
    monkeypatch.setattr(basekit_logging, "has_logging_handlers", lambda _: False)

    try:
        logger = fast_domain.get_fast_domain_logger("fast_domain.test_logging")
        logger.debug("debug record")
        logger.warning("warning record")
        logger.error("error record")
        for handler in package_logger.handlers:
            handler.flush()

        file_handler = next(
            handler
            for handler in package_logger.handlers
            if isinstance(handler, logging.FileHandler)
        )
        log_contents = Path(file_handler.baseFilename).read_text(encoding="utf-8")

        assert ("debug record" in log_contents) is debug_is_written
        assert "warning record" in log_contents
        assert "error record" in log_contents
    finally:
        for handler in package_logger.handlers[:]:
            package_logger.removeHandler(handler)
            handler.close()
        for handler in original_handlers:
            package_logger.addHandler(handler)
        package_logger.setLevel(original_level)
        if was_configured:
            basekit_logging._configured_logger_names.add("fast_domain")
        else:
            basekit_logging._configured_logger_names.discard("fast_domain")


def test_all_fast_domain_loggers_use_shared_accessor():
    source_root = Path(__file__).parents[2] / "src" / "fast_domain"
    init_path = source_root / "__init__.py"
    init_source = init_path.read_text(encoding="utf-8")

    assert "level=config.log_level" in init_source

    for module_path in source_root.rglob("*.py"):
        if module_path == init_path:
            continue

        module_tree = ast.parse(module_path.read_text(encoding="utf-8"))
        # Protect the shared accessor invariant from new direct logger imports.
        direct_logger_imports = [
            node
            for node in ast.walk(module_tree)
            if (
                isinstance(node, ast.Import)
                and any(alias.name == "basekit.logging" for alias in node.names)
            )
            or (
                isinstance(node, ast.ImportFrom)
                and (
                    (
                        node.module == "basekit.logging"
                        and any(
                            alias.name in {"get_logger", "*"}
                            for alias in node.names
                        )
                    )
                    or (
                        node.module == "basekit"
                        and any(alias.name == "logging" for alias in node.names)
                    )
                )
            )
        ]

        assert not direct_logger_imports, module_path.relative_to(source_root)
