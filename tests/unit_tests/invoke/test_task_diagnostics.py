"""Unit tests for the TaskSummary diagnostics builder."""

from __future__ import annotations

from types import SimpleNamespace

from fast_domain.invoke.diagnostics import (
    DEFAULT_ANOMALY_COUNT_KEYS,
    TaskSummary,
)


def test_positive_anomaly_count_flips_has_anomaly():
    summary = TaskSummary("alpha.run")
    summary.add_count("errors", 3)
    assert summary.has_anomaly is True


def test_boolean_true_count_does_not_flip_has_anomaly():
    summary = TaskSummary("alpha.run")
    summary.add_count("errors", True)
    assert summary.has_anomaly is False


def test_zero_or_negative_anomaly_count_does_not_flip_has_anomaly():
    summary = TaskSummary("alpha.run")
    summary.add_count("errors", 0)
    summary.add_count("failed", -1)
    assert summary.has_anomaly is False


def test_count_outside_anomaly_keys_does_not_flip_has_anomaly():
    summary = TaskSummary("alpha.run")
    summary.add_count("processed", 42)
    assert summary.has_anomaly is False


def test_constructor_extends_default_anomaly_keys():
    summary = TaskSummary(
        "alpha.run", anomaly_count_keys=DEFAULT_ANOMALY_COUNT_KEYS | {"quarantined"}
    )
    summary.add_count("quarantined", 1)
    assert summary.has_anomaly is True


def test_add_detail_with_anomaly_flips_has_anomaly():
    summary = TaskSummary("alpha.run")
    summary.add_detail("unexpected row", anomaly=True)
    assert summary.has_anomaly is True
    assert summary.details == ["unexpected row"]


def test_add_detail_beyond_limit_is_omitted():
    summary = TaskSummary("alpha.run", detail_limit=2)
    summary.add_detail("first")
    summary.add_detail("second")
    summary.add_detail("third")
    assert summary.details == ["first", "second"]
    assert summary.omitted_details == 1


def test_to_dict_includes_counts_at_top_level_and_nested():
    summary = TaskSummary("alpha.run")
    summary.add_count("processed", 5, note="rows")
    summary.add_detail("note")

    data = summary.to_dict()

    assert data["task"] == "alpha.run"
    assert data["has_anomaly"] is False
    assert data["counts"] == {"processed": 5}
    assert data["processed"] == 5
    assert data["details"] == ["note"]
    assert data["detail_count"] == 1
    assert data["omitted_detail_count"] == 0


def test_emit_prints_format_and_returns_to_dict(capsys):
    summary = TaskSummary("alpha.run")
    summary.add_count("errors", 1)

    result = summary.emit()

    captured = capsys.readouterr()
    assert "[alpha.run]" in captured.out
    assert "errors=1" in captured.out
    assert "has_anomaly=True" in captured.out
    assert result == summary.to_dict()


def test_console_encoding_fallback_replaces_unencodable_characters(monkeypatch):
    monkeypatch.setattr(
        "sys.__stdout__", SimpleNamespace(encoding="cp932"), raising=False
    )
    summary = TaskSummary("alpha.run")

    summary.add_detail("\U0001f600 unsupported glyph")

    assert summary.details == ["? unsupported glyph"]
