"""Test-only row with a restrictive auth user foreign key."""

from __future__ import annotations

from repom.database import Base
from sqlalchemy import DDL, ForeignKey, Integer, event
from sqlalchemy.orm import Mapped, mapped_column

from fast_domain.auth.models import User  # noqa: F401


class UserOwnedRow(Base):
    __tablename__ = "test_user_owned_rows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("auth_users.id"), nullable=False)


# The shared SQLite test fixture does not enable foreign-key enforcement.
event.listen(
    UserOwnedRow.__table__,
    "after_create",
    DDL("""
        CREATE TRIGGER IF NOT EXISTS test_user_owned_rows_restrict_delete
        BEFORE DELETE ON auth_users FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM test_user_owned_rows WHERE user_id = OLD.id
        )
        BEGIN SELECT RAISE(ABORT, 'FOREIGN KEY constraint failed'); END
    """).execute_if(dialect="sqlite"),
)


__all__ = ["UserOwnedRow"]
