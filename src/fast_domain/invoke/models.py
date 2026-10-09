"""Invoke タスク実行ログモデル"""

from datetime import datetime
from enum import Enum
from typing import Optional

from repom.custom_types import UTCDateTime
from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from fast_domain.repom import BaseModelAuto


class TaskStatus(str, Enum):
    """タスク実行ステータス

    OpenAPI スキーマにも列挙値として公開される。
    """

    queued = "queued"
    running = "running"
    success = "success"
    error = "error"


CANCELLATION_OPTION_KEY = "cancellation"
PID_CREATE_TIME_OPTION_KEY = "pid_create_time"


def is_cancellation_marked(option_json: Optional[dict]) -> bool:
    """option_json が TaskLogManager.record_cancellation の書き込んだキャンセル
    マーカーを持つか判定する。worker シャットダウン等によるキャンセルを、
    本物の失敗と区別するために使う。"""
    marker = (option_json or {}).get(CANCELLATION_OPTION_KEY)
    return isinstance(marker, dict) and marker.get("cancelled") is True


def cancellation_timed_out(option_json: Optional[dict]) -> bool:
    """キャンセルマーカーが timed_out=True (タイムアウト由来のキャンセル) か
    判定する。マーカーが無い場合や timed_out=False の場合は False。"""
    marker = (option_json or {}).get(CANCELLATION_OPTION_KEY)
    return isinstance(marker, dict) and marker.get("timed_out") is True


class TaskLog(BaseModelAuto, use_created_at=True):
    """Invoke タスク実行ログモデル

    タスクの実行状態を記録し、重複実行を防止します。

    Attributes:
        task_name: タスク名（例: "db.migrate", "dev.test"）
        status: 実行ステータス（queued / running / success / error）
        error_type: エラータイプ（エラーがない場合は空文字）
        message: 実行ログメッセージ（標準出力キャプチャ）
        option_json: オプション情報（JSON形式）
        pid: プロセスID
        arq_job_id: arq ジョブID（非同期実行時のみ設定）
        started_at: 実行開始日時
        finished_at: 実行完了日時
        created_at: 作成日時（自動設定）
    """

    __tablename__ = "task_logs"
    __table_args__ = (
        Index("ix_task_logs_task_name_id", "task_name", "id"),
        Index("ix_task_logs_status_task_name_id", "status", "task_name", "id"),
        Index("ix_task_logs_created_at", "created_at"),
    )

    task_name: Mapped[str] = mapped_column(
        String(255), nullable=False, info={"description": "タスク名"}
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=TaskStatus.queued.value,
        info={"description": "実行ステータス"},
    )
    error_type: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", info={"description": "エラータイプ"}
    )
    message: Mapped[str] = mapped_column(
        Text, nullable=False, default="", info={"description": "実行ログメッセージ"}
    )
    option_json: Mapped[Optional[dict]] = mapped_column(
        JSON, info={"description": "オプション情報（JSON）"}
    )
    resource_keys: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, info={"description": "Task resource lock keys"}
    )
    pid: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, info={"description": "プロセスID"}
    )
    arq_job_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, default=None, info={"description": "arq ジョブID"}
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        UTCDateTime,
        nullable=True,
        default=None,
        info={"description": "実行開始日時"},
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        UTCDateTime,
        nullable=True,
        default=None,
        info={"description": "実行完了日時"},
    )

    @BaseModelAuto.response_field(has_error=bool, resource_keys=list[str])
    def to_dict(self):
        """Convert to dict and add the computed has_error field."""
        data = super().to_dict()
        option_json = data.get("option_json")
        if isinstance(option_json, dict):
            resource_claims = option_json.get("resource_claims")
            if isinstance(resource_claims, dict):
                option_json = dict(option_json)
                option_json["resource_claims"] = list(resource_claims)
                data["option_json"] = option_json
        data.update(
            {
                "has_error": (
                    not is_cancellation_marked(self.option_json)
                    and (
                        self.status == TaskStatus.error.value or bool(self.error_type)
                    )
                ),
            }
        )
        return data


class RemoteResourceOwnership(BaseModelAuto, use_created_at=True):
    """Durable fail-closed ownership record for a remote task resource."""

    __tablename__ = "remote_resource_ownerships"
    __table_args__ = (Index("ix_remote_resource_ownerships_status", "status"),)

    resource_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    policy: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="held")
    token: Mapped[str] = mapped_column(String(255), nullable=False)
    host_id: Mapped[str] = mapped_column(String(255), nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    task_log_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    released_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    quarantine_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")


class RemoteResourceRecoveryAudit(BaseModelAuto, use_created_at=True):
    """Immutable operator recovery evidence retained after TaskLog cleanup."""

    __tablename__ = "remote_resource_recovery_audits"

    resource_key: Mapped[str] = mapped_column(String(255), nullable=False)
    ownership_id: Mapped[int] = mapped_column(
        ForeignKey("remote_resource_ownerships.id"), nullable=False
    )
    token: Mapped[str] = mapped_column(String(255), nullable=False)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str] = mapped_column(Text, nullable=False)
    confirmed_stopped: Mapped[bool] = mapped_column(nullable=False)
    recovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    previous_host_id: Mapped[str] = mapped_column(String(255), nullable=False)
    previous_pid: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_task_log_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    previous_acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    previous_status: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_policy: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_quarantine_reason: Mapped[str] = mapped_column(Text, nullable=False)
