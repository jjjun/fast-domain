from typing import List

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from fast_domain.repom import BaseModelAuto


class CategoryModel(BaseModelAuto):
    """Shared category model for response schema tests."""
    __tablename__ = 'categories'

    use_id = True
    name: Mapped[str] = mapped_column(String(100), nullable=False)

    @BaseModelAuto.response_field(products=List['ProductResponse'])  # noqa: F821
    def to_dict(self):
        data = super().to_dict()
        data['products'] = []
        return data
