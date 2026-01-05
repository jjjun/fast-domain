"""Task logging schemas for API."""
from fast_domain.invoke.models import TaskLog


# Response スキーマを自動生成
TaskLogResponse = TaskLog.get_response_schema()
