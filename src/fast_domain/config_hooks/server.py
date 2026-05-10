import os
from dataclasses import dataclass


def apply_server_env_overrides(config: dataclass) -> None:
    """Apply server runtime overrides from environment variables.

    FAST_DOMAIN_SERVER_PORT を読んで config.server_port を上書きします。
    CI/CD でポート衝突を避けたい場合や、e2e スクリプトの接続先を切り替えたい場合に
    downstream project の hook_config() から呼び出せます。
    """
    if not hasattr(config, "server_port"):
        return

    raw_server_port = os.getenv("FAST_DOMAIN_SERVER_PORT")
    if raw_server_port is None:
        return

    try:
        config.server_port = int(raw_server_port)
    except ValueError as exc:
        raise ValueError("FAST_DOMAIN_SERVER_PORT must be an integer") from exc
