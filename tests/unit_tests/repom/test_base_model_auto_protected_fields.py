from repom import SoftDeletableMixin
from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from fast_domain.repom import BaseModelAuto


class SoftDeleteAutoModel(BaseModelAuto, SoftDeletableMixin):
    __tablename__ = "soft_delete_auto_model"

    name: Mapped[str] = mapped_column(String(100), nullable=False)


class NaturalKeyAutoModel(BaseModelAuto, use_id=False):
    __tablename__ = "natural_key_auto_model"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)


class NaturalKeyCreateOptInModel(BaseModelAuto, use_id=False):
    __tablename__ = "natural_key_create_opt_in_model"

    key: Mapped[str] = mapped_column(
        String(50), primary_key=True, info={"in_create": True}
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)


class ServerManagedAutoModel(BaseModelAuto):
    __tablename__ = "server_managed_auto_model"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    managed_value: Mapped[int] = mapped_column(
        Integer, nullable=False, info={"server_managed": True}
    )


class SensitiveResponseAutoModel(BaseModelAuto):
    __tablename__ = "sensitive_response_auto_model"
    sensitive_fields = {"secret", "exposed_secret"}

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    secret: Mapped[str] = mapped_column(String(100), nullable=False)
    exposed_secret: Mapped[str] = mapped_column(
        String(100), nullable=False, info={"in_response": True}
    )


def test_soft_delete_marker_is_excluded_from_create_and_update_schemas():
    assert "deleted_at" not in SoftDeleteAutoModel.get_create_schema().model_fields
    assert "deleted_at" not in SoftDeleteAutoModel.get_update_schema().model_fields


def test_natural_primary_key_is_excluded_from_create_and_update_schemas():
    assert "key" not in NaturalKeyAutoModel.get_create_schema().model_fields
    assert "key" not in NaturalKeyAutoModel.get_update_schema().model_fields


def test_natural_primary_key_can_be_opted_into_create_schema():
    assert "key" in NaturalKeyCreateOptInModel.get_create_schema().model_fields
    assert "key" not in NaturalKeyCreateOptInModel.get_update_schema().model_fields


def test_server_managed_column_is_excluded_from_create_and_update_schemas():
    assert "managed_value" not in ServerManagedAutoModel.get_create_schema().model_fields
    assert "managed_value" not in ServerManagedAutoModel.get_update_schema().model_fields


def test_sensitive_response_field_is_excluded_unless_opted_in():
    fields = SensitiveResponseAutoModel.get_response_schema().model_fields

    assert "secret" not in fields
    assert "exposed_secret" in fields
