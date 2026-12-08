from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.database import get_session
from app.main import create_app


@pytest.mark.parametrize("demo_mode", [False, True])
def test_public_configuration_only_exposes_demo_mode(settings, demo_mode):
    settings.demo_mode = demo_mode
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/config")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"demo_mode": demo_mode}


@pytest.mark.parametrize("method,path", [
    ("POST", "/api/requests"), ("POST", "/api/requests/"),
    ("POST", "/api/requests/1/claim"), ("POST", "/api/requests/1/start"),
    ("POST", "/api/requests/1/resolve"), ("POST", "/%61pi/requests"),
    ("PUT", "/api/requests/1"), ("PATCH", "/api/requests/1"),
    ("DELETE", "/api/requests/1"),
])
def test_demo_rejects_writes_before_parsing_or_database_access(settings, method, path):
    settings.demo_mode = True
    with TestClient(create_app(settings)) as client:
        # Invalid JSON and an unreachable database must not bypass the demo guard.
        response = client.request(method, path, content="not JSON")
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    assert "read-only" in response.json()["detail"]


def test_demo_keeps_browsing_available_and_cannot_change_requests(
    api_client, settings, migrated_postgres_connection, request_payload
):
    record = api_client.post("/api/requests", json=request_payload).json()
    demo_settings = settings.model_copy(update={"demo_mode": True})
    application = create_app(demo_settings)

    def test_session():
        with Session(bind=migrated_postgres_connection,
                     join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
            yield session

    application.dependency_overrides[get_session] = test_session
    with TestClient(application) as client:
        assert client.get("/api/requests").json()["items"] == [record]
        assert client.get(f'/api/requests/{record["id"]}/tracking').json() == {
            "request": record, "position": 1,
        }
        assert client.get("/api/analytics").json()["total_requests"] == 1
        assert client.post("/api/requests", json=request_payload).status_code == 403
        for action in ("claim", "start", "resolve"):
            assert client.post(f'/api/requests/{record["id"]}/{action}',
                               json={"ta_name": "Alex Example"}).status_code == 403
        assert client.get(f'/api/requests/{record["id"]}').json() == record
        assert client.get("/api/analytics").json()["total_requests"] == 1
