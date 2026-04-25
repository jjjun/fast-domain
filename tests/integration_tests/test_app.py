"""Integration tests for FastAPI application."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """Create a test client for the FastAPI app."""
    from fast_domain import create_app

    app = create_app()
    return TestClient(app)


def test_root_endpoint(client):
    """Test root endpoint."""
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_docs_endpoint(client):
    """Test OpenAPI docs endpoint."""
    response = client.get("/docs")
    assert response.status_code == 200


def test_openapi_json(client):
    """Test OpenAPI JSON endpoint."""
    response = client.get("/openapi.json")
    assert response.status_code == 200
    data = response.json()
    assert "openapi" in data
    assert "info" in data
    assert "paths" in data


def test_docs_and_openapi_can_be_disabled_from_config(monkeypatch):
    """Production config can remove the public docs and OpenAPI routes."""
    from fast_domain import create_app
    from fast_domain.config import config

    monkeypatch.setattr(config, "docs_url", None)
    monkeypatch.setattr(config, "redoc_url", None)
    monkeypatch.setattr(config, "openapi_url", None)

    app = create_app()
    local_client = TestClient(app)

    assert local_client.get("/docs").status_code == 404
    assert local_client.get("/redoc").status_code == 404
    assert local_client.get("/openapi.json").status_code == 404
