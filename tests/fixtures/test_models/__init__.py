"""Test models for fast-domain testing.

このモジュールはfast-domainのテストで使用する共通のベースクラスと
ユーティリティ関数を提供します。

repom依存:
- BaseModel: SQLAlchemy ORMの基底クラス
- get_plural_tablename: ファイル名から複数形のテーブル名を生成

使用例:
    from . import BaseModel, get_plural_tablename

    class User(BaseModel):
        __tablename__ = get_plural_tablename(__file__)
        name: Mapped[str] = mapped_column(String(100))
"""
from repom.base_model import BaseModel
from repom.utility import get_plural_tablename

__all__ = ['BaseModel', 'get_plural_tablename']
