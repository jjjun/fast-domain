"""Invoke タスク統合の設定"""

from dataclasses import dataclass, field


@dataclass
class TaskConfig:
    """Invoke タスク統合の設定

    Attributes:
        enable: Invoke タスク機能を有効化（ルーター自動登録）
        task_directory: タスクファイルが配置されているディレクトリ（相対パスまたは絶対パス）
                       デフォルトは "tasks" (root_path/tasks)
        task_packages: タスクパッケージ名（複数指定可能、repom discovery 使用）
                      例: "myapp.tasks" または ["myapp.tasks", "shared.tasks"]
        recursive: サブディレクトリも再帰的に探索するか（デフォルト: True）
        namespace_name: 最上位の名前空間名（オプション）
        enable_tracking: タスクの実行状態を DB に記録するか（デフォルト: True）
        enable_message_logging: 標準出力/エラーを記録するか（デフォルト: True）
        check_duplicate: 重複実行をチェックするか（デフォルト: True）
        block_without_psutil: psutil なし時にブロックするか（デフォルト: True）
    """

    enable: bool = field(default=False)
    task_directory: str | None = field(default="tasks")  # 旧式（ディレクトリベース）
    task_packages: str | list[str] | None = field(default=None)  # 新式（パッケージベース、repom discovery）
    recursive: bool = field(default=True)
    namespace_name: str | None = field(default=None)
    enable_tracking: bool = field(default=True)
    enable_message_logging: bool = field(default=True)
    check_duplicate: bool = field(default=True)
    block_without_psutil: bool = field(default=True)

    def get_task_packages(self) -> list[str]:
        """タスクパッケージを取得（repom discovery 用）

        task_packages が設定されている場合はそれを使用。
        未設定の場合は空リストを返す（旧式の task_directory を使用）。

        Returns:
            タスクパッケージ名のリスト
        """
        from repom._.discovery import normalize_paths
        return normalize_paths(self.task_packages)
