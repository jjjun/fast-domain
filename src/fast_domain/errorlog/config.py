"""Configuration for structured API and internal error capture."""

from dataclasses import dataclass, field

from fast_domain.redaction import DEFAULT_SECRET_KEY_PATTERN


@dataclass
class ErrorLogConfig:
    enable: bool = False
    router_path: str = "fast_domain.errorlog.api"
    max_message_chars: int = 8192
    retention_days: int | None = None
    queue_size: int = 1000
    batch_size: int = 50
    flush_interval_seconds: float = 1.0
    dedup_window_seconds: float = 5.0
    dedup_key_strategy: str = "message"
    dedup_max_entries: int = 1000
    capture_logger_prefixes: list[str] = field(default_factory=lambda: ["fast_domain"])
    secret_key_pattern: str = DEFAULT_SECRET_KEY_PATTERN
    redact_patterns: list[str] = field(default_factory=list)
    environment_secret_keys: list[str] = field(default_factory=list)
    persist_synchronously: bool = False
