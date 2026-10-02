from fast_domain.scripts.run_e2e import RunConfig


def make_run_config(
    target: str,
    *,
    script_args: list[str] | None = None,
) -> RunConfig:
    return RunConfig(
        target=target,
        base_url="http://localhost:8111",
        admin_email="admin@localhost",
        admin_password="admin123",
        no_server=True,
        keep_server_on_failure=False,
        server_timeout_seconds=1.0,
        script_args=script_args or [],
    )
