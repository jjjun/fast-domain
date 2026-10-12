from repom.config import config as repom_config
from repom.postgres.config import PgAdminConfig, PostgresConfig

from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
    warn_result,
)


def check_postgres_credentials(
    ctx: SecurityCheckContext,
) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    postgres = repom_config.postgres
    default_postgres = PostgresConfig()
    weak_passwords = {
        "",
        "repom_dev",
        "CHANGE_ME",
        "postgres",
        "password",
        "admin",
        default_postgres.password,
    }
    results: list[SecurityCheckResult] = []
    if postgres.user == default_postgres.user:
        results.append(
            fail_result(
                "PostgreSQL user is not the repom default",
                (
                    f"user={postgres.user!r}; rotate with "
                    "repom.postgres.rotate-credentials before production."
                ),
            )
        )
    else:
        results.append(pass_result("PostgreSQL user is not the repom default"))

    password = postgres.password or ""
    if password.lower() in {value.lower() for value in weak_passwords}:
        results.append(
            fail_result(
                "PostgreSQL password is not weak/default",
                (
                    "Use a production secret and rotate existing volumes with "
                    "repom.postgres.rotate-credentials."
                ),
            )
        )
    elif len(password) < 16:
        results.append(
            warn_result("PostgreSQL password length", "Password is shorter than 16 characters.")
        )
    else:
        results.append(pass_result("PostgreSQL password is not weak/default"))
    return results


def check_production_database_backend(
    ctx: SecurityCheckContext,
) -> list[SecurityCheckResult]:
    """Require PostgreSQL in production and warn when running outside production."""
    label = "Database backend is PostgreSQL in production"
    db_type = repom_config.db_type
    if not ctx.is_prod:
        return [
            warn_result(
                label,
                f"production-only requirement was skipped; current backend: {db_type!r}.",
            )
        ]
    if db_type != "postgres":
        return [fail_result(label, f"current backend: {db_type!r}.")]
    return [pass_result(label)]


def check_sql_echo(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    if repom_config.enable_sqlalchemy_echo:
        return [warn_result("SQLAlchemy echo logging is disabled", "SQL echo is enabled.")]
    return [pass_result("SQLAlchemy echo logging is disabled")]


def check_pgadmin(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    pgadmin = repom_config.pgadmin
    results: list[SecurityCheckResult] = []
    if not pgadmin.container.enabled:
        results.append(pass_result("pgAdmin container is disabled"))
    else:
        results.append(
            fail_result(
                "pgAdmin container is disabled",
                (
                    "Do not enable pgAdmin in production; rotate with "
                    "repom.pgadmin.rotate-password if this volume was initialized "
                    "with a weak password."
                ),
            )
        )
    weak_pgadmin_passwords = {"", "admin", "CHANGE_ME", PgAdminConfig().password}
    if pgadmin.password.lower() in {value.lower() for value in weak_pgadmin_passwords}:
        results.append(
            fail_result(
                "pgAdmin password is not default",
                "Default pgAdmin password is admin; use repom.pgadmin.rotate-password.",
            )
        )
    else:
        results.append(pass_result("pgAdmin password is not default"))
    return results


def check_redis(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    password = repom_config.redis.password or ""
    if not password.strip():
        return [
            warn_result(
                "Redis password is set",
                (
                    "Unauthenticated Redis must be private-interface bound and "
                    "firewalled, or rotate with repom.redis.rotate-password."
                ),
            )
        ]
    results = [pass_result("Redis password is set")]
    weak_passwords = {"CHANGE_ME", "repom_dev", "redis", "password", "admin"}
    if password.lower() in {value.lower() for value in weak_passwords}:
        results.append(
            fail_result(
                "Redis password is not weak/default",
                "Use a production secret and rotate with repom.redis.rotate-password.",
            )
        )
    else:
        results.append(pass_result("Redis password is not weak/default"))
    return results
