"""Tests for BaseModelAuto subclassing via __init_subclass__ parameter style

Adopted from repom's tests/unit_tests/test_subclass_parameter_style.py.
Seventeen of its twenty tests pin BaseModel.__init_subclass__ parameter and
class-attribute styles and stayed in repom (repom commit 911f155); only the
three tests that exercised BaseModelAuto specifically moved here, along with
the four model classes they and BaseModelAuto's subclassing contract depend
on.
"""

from typing import Optional

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from fast_domain.repom import BaseModelAuto


class ModelFromAutoDefault(BaseModelAuto):
    """BaseModelAuto のデフォルト（use_id=True）を継承"""
    __tablename__ = "model_from_auto_default"
    name: Mapped[Optional[str]] = mapped_column(String(100))


class ModelFromAutoWithoutId(BaseModelAuto, use_id=False):
    """BaseModelAuto を継承し、パラメータで use_id=False"""
    __tablename__ = "model_from_auto_without_id"
    code: Mapped[str] = mapped_column(String(50), primary_key=True)
    name: Mapped[Optional[str]] = mapped_column(String(100))


class ModelFromAutoWithId(BaseModelAuto):
    """BaseModelAuto を継承し、クラス属性で use_id=True"""
    __tablename__ = "model_from_auto_with_id"
    use_id = True
    name: Mapped[Optional[str]] = mapped_column(String(100))


class ModelFromAutoWithIdParam(BaseModelAuto, use_id=True):
    """BaseModelAuto を継承し、パラメータで use_id=True"""
    __tablename__ = "model_from_auto_with_id_param"
    name: Mapped[Optional[str]] = mapped_column(String(100))


def test_base_model_auto_default_no_id():
    """BaseModelAuto のデフォルト（use_id=True）を継承した場合、id がある"""
    assert hasattr(ModelFromAutoDefault, 'id')
    assert 'id' in [col.name for col in ModelFromAutoDefault.__table__.columns]


def test_base_model_auto_with_id_classattr():
    """BaseModelAuto を継承し、クラス属性で use_id=True を指定した場合、id がある"""
    assert hasattr(ModelFromAutoWithId, 'id')
    assert 'id' in [col.name for col in ModelFromAutoWithId.__table__.columns]


def test_base_model_auto_with_id_param():
    """BaseModelAuto を継承し、パラメータで use_id=True を指定した場合、id がある"""
    assert hasattr(ModelFromAutoWithIdParam, 'id')
    assert 'id' in [col.name for col in ModelFromAutoWithIdParam.__table__.columns]
