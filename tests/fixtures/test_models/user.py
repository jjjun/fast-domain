"""Test User model."""
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from . import BaseModel, get_plural_tablename


class User(BaseModel):
    """Test user model for auto-import testing."""
    __tablename__ = get_plural_tablename(__file__)

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
