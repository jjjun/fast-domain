"""Task result diagnostics builder producing the tracked-task ``has_anomaly`` contract.

``TaskSummary.to_dict()`` is the shape ``fast_domain.invoke.health`` expects when a
tracked task returns a structured result: ``has_anomaly`` drives the opt-in
``expected_outcome.flag_result_anomaly`` health check (reported as
``result_has_anomaly``), and callers can extend the anomaly-triggering count keys
without losing the framework defaults.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any, Iterable

DEFAULT_DETAIL_LIMIT = 20
DEFAULT_ANOMALY_COUNT_KEYS = frozenset(
    {
        "error",
        "errors",
        "failed",
        "failures",
        "unresolved",
        "mismatches",
    }
)


@dataclass
class TaskSummary:
    """Build a compact human-readable and machine-readable task diagnostics summary."""

    title: str
    anomaly_count_keys: Iterable[str] = field(
        default=DEFAULT_ANOMALY_COUNT_KEYS, kw_only=True
    )
    detail_limit: int = field(default=DEFAULT_DETAIL_LIMIT, kw_only=True)
    counts: dict[str, Any] = field(default_factory=dict, init=False)
    count_notes: dict[str, str] = field(default_factory=dict, init=False)
    details: list[str] = field(default_factory=list, init=False)
    omitted_details: int = field(default=0, init=False)
    has_anomaly: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self.anomaly_count_keys = frozenset(self.anomaly_count_keys)

    def add_count(self, key: str, value: Any, *, note: str | None = None) -> None:
        self.counts[key] = value
        if note:
            self.count_notes[key] = note
        if key in self.anomaly_count_keys and self._is_positive_number(value):
            self.has_anomaly = True

    def add_counts(self, counts: dict[str, Any]) -> None:
        for key, value in counts.items():
            self.add_count(key, value)

    def add_detail(self, detail: object, *, anomaly: bool = False) -> None:
        if anomaly:
            self.has_anomaly = True
        if len(self.details) >= self.detail_limit:
            self.omitted_details += 1
            return
        self.details.append(_safe_console_text(detail))

    def emit(self) -> dict[str, Any]:
        print(self.format())
        return self.to_dict()

    def format(self) -> str:
        lines = [f"[{self.title}]"]
        for key, value in self.counts.items():
            suffix = ""
            note = self.count_notes.get(key)
            if note:
                suffix = f" ({note})"
            lines.append(f"  {key}={value}{suffix}")
        lines.append(f"  has_anomaly={self.has_anomaly}")
        if self.details:
            lines.append("  details:")
            lines.extend(f"    {detail}" for detail in self.details)
        if self.omitted_details:
            lines.append(f"    ... and {self.omitted_details} more")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        data = {
            "task": self.title,
            "counts": dict(self.counts),
            "has_anomaly": self.has_anomaly,
            "detail_count": len(self.details) + self.omitted_details,
            "omitted_detail_count": self.omitted_details,
        }
        data.update(self.counts)
        if self.details:
            data["details"] = list(self.details)
        return data

    @staticmethod
    def _is_positive_number(value: Any) -> bool:
        if isinstance(value, bool):
            return False
        if isinstance(value, (int, float)):
            return value > 0
        return False


def _safe_console_text(value: object) -> str:
    text = str(value)
    encoding = getattr(sys.__stdout__, "encoding", None) or "utf-8"
    return text.encode(encoding, errors="replace").decode(encoding, errors="replace")
