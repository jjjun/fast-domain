"""Test Product model."""
from sqlalchemy import Float, String
from sqlalchemy.orm import Mapped, mapped_column

from . import BaseModel, get_plural_tablename


class Product(BaseModel):
    """Test product model for auto-import testing."""
    __tablename__ = get_plural_tablename(__file__)

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
