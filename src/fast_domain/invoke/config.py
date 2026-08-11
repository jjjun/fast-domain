"""Invoke タスク統合の設定"""

from dataclasses import dataclass, field


@dataclass
class TaskConfig:
    """Invoke タスク統合の設定

    Attributes:
        enable: Invoke タスク機能を有効化（ルーター自動登録）
        task_packages: タスクパッケージ名（複数指定可能、repom discovery 使用）
                      例: "myapp.tasks" または ["myapp.tasks", "shared.tasks"]
        namespace_name: 最上位の名前空間名（オプション）
        enable_tracking: タスクの実行状態を DB に記録するか（デフォルト: True）
        enable_message_logging: 標準出力/エラーを記録するか（デフォルト: True）
        max_stored_message_chars: TaskLog.message and sync API stdout/stderr cap
                                  (default: 65536)
        sync_timeout_seconds: 同期 API 実行の上限秒数（デフォルト: 300.0）
        sync_max_concurrency: 同期 API 実行の同時実行上限（デフォルト: 4）
        check_duplicate: 重複実行をチェックするか（デフォルト: True）
        block_without_psutil: psutil なし時にブロックするか（デフォルト: True）
        task_log_retention_days: TaskLog の保持日数（デフォルト: 30）
        enable_stale_task_reconciliation: stale な TaskLog を定期的に確定する
                                          cron を有効化するか（デフォルト: False）
        stale_task_timeout_grace_seconds: 宣言された arq timeout に加算する猶予秒数
                                          （デフォルト: 60.0）
    """

    enable: bool = field(default=False)
    task_packages: str | list[str] | None = field(default=None)
    namespace_name: str | None = field(default=None)
    enable_tracking: bool = field(default=True)
    enable_message_logging: bool = field(default=True)
    max_stored_message_chars: int = field(default=65536)
    sync_timeout_seconds: float = field(default=300.0)
    sync_max_concurrency: int = field(default=4)
    check_duplicate: bool = field(default=True)
    block_without_psutil: bool = field(default=True)
    task_log_retention_days: int = field(default=30)
    enable_stale_task_reconciliation: bool = field(default=False)
    stale_task_timeout_grace_seconds: float = field(default=60.0)

    def get_task_packages(self) -> list[str]:
        """タスクパッケージを取得（repom discovery 用）

        task_packages が設定されている場合はそれを使用し、
        未設定の場合は空リストを返します。

        Returns:
            タスクパッケージ名のリスト
        """
        from basekit.discovery import normalize_paths

        return normalize_paths(self.task_packages)
