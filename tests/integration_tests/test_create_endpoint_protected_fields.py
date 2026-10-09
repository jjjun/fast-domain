from datetime import datetime

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel, ConfigDict
from repom import BaseRepository, SoftDeletableMixin
from repom.database import get_db_session
from sqlalchemy import String
from sqlalchemy.orm import Mapped, Session, mapped_column

from fast_domain.endpoints import create_endpoint
from fast_domain.repom import BaseModelAuto


class SoftDeleteCreateModel(BaseModelAuto, SoftDeletableMixin):
    __tablename__ = "soft_delete_create_model"

    name: Mapped[str] = mapped_column(String(100), nullable=False)


class SoftDeleteCreateRepository(BaseRepository[SoftDeleteCreateModel]):
    pass


class ExtraCreatePayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str


class ExplicitProtectedFieldsPayload(BaseModel):
    id: int
    name: str
    deleted_at: datetime


SoftDeleteCreateSchema = SoftDeleteCreateModel.get_create_schema()


def _create_app(payload_schema: type[BaseModel]) -> FastAPI:
    router = APIRouter()

    @router.post("/records")
    @create_endpoint(SoftDeleteCreateRepository)
    def create_record(
        payload: payload_schema,
        session: Session = Depends(get_db_session),
    ):
        pass

    app = FastAPI()
    app.include_router(router)
    return app


def test_auto_create_schema_ignores_deleted_at_and_record_is_visible(
    db_test, test_client_factory
):
    name = "auto-create-record"
    client = test_client_factory(_create_app(SoftDeleteCreateSchema))

    response = client.post(
        "/records",
        json={"name": name, "deleted_at": "2020-01-01T00:00:00Z"},
    )

    assert response.status_code == 200
    records = SoftDeleteCreateRepository(session=db_test).find(
        filters=[SoftDeleteCreateModel.name == name], limit=10
    )
    assert len(records) == 1
    assert records[0].deleted_at is None


def test_create_endpoint_drops_unmodeled_primary_key_and_deleted_at_extras(
    db_test, test_client_factory
):
    name = "permissive-create-record"
    client = test_client_factory(_create_app(ExtraCreatePayload))

    response = client.post(
        "/records",
        json={
            "id": 987654,
            "name": name,
            "deleted_at": "2020-01-01T00:00:00Z",
        },
    )

    assert response.status_code == 200
    records = SoftDeleteCreateRepository(session=db_test).find(
        filters=[SoftDeleteCreateModel.name == name], limit=10
    )
    assert len(records) == 1
    assert records[0].id != 987654
    assert records[0].deleted_at is None


def test_create_endpoint_keeps_fields_declared_by_payload_schema(
    db_test, test_client_factory
):
    record_id = 987655
    client = test_client_factory(_create_app(ExplicitProtectedFieldsPayload))

    response = client.post(
        "/records",
        json={
            "id": record_id,
            "name": "explicit-protected-fields-record",
            "deleted_at": "2020-01-01T00:00:00Z",
        },
    )

    assert response.status_code == 200
    record = db_test.query(SoftDeleteCreateModel).filter_by(id=record_id).one()
    assert record.deleted_at is not None
