"""Helpers for objects that stand in for ``fast_domain.config.config`` in tests."""

import logging
from typing import TypeVar

ConfigT = TypeVar("ConfigT")


def set_logger_settings(config: ConfigT) -> ConfigT:
    """Give a stand-in config the settings that ``get_fast_domain_logger`` reads.

    Call it on every object that replaces ``fast_domain.config.config`` (or the
    value ``fast_domain._get_config()`` returns) when the code under test can
    create a logger: it logs, or it imports a module that creates its logger at
    import time.

    Without it, a ``MagicMock`` answers each of these attributes with another
    mock. ``os.fspath()`` of that mock is ``MagicMock/config.log_file_path/<id>``,
    so the logger factory opens a log file under that directory in the working
    directory, and the truthy ``enable_sqlalchemy_echo`` mock switches SQLAlchemy
    echo on for the rest of the run. A ``SimpleNamespace`` without these
    attributes raises ``AttributeError`` instead.

    With ``log_file_path`` set to ``None`` the factory configures no handler, so
    ``log_level`` is not applied to anything; it only has to be a real level.
    """
    config.log_file_path = None
    config.log_level = logging.DEBUG
    config.enable_sqlalchemy_echo = False
    config.sqlalchemy_echo_level = "INFO"
    return config
