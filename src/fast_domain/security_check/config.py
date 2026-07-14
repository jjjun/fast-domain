"""Configuration for production security checks."""

from dataclasses import dataclass, field

from basekit.discovery import normalize_paths


@dataclass
class SecurityCheckConfig:
    """Extensions that contribute security checks to a downstream report."""

    check_packages: str | list[str] | None = field(default=None)

    def get_check_packages(self) -> list[str]:
        return normalize_paths(self.check_packages)
