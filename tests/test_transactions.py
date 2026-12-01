from contextlib import contextmanager

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

from app.database import create_database_engine
from app.main import create_app


@contextmanager
def reject_commits(engine):
    # Deferred triggers run at the real COMMIT, after the endpoint has written its row.
    # This function and trigger exist only in the test's disposable schema.
    with engine.begin() as connection:
        connection.execute(text("""
            CREATE FUNCTION reject_request_commit() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'private-commit-detail' USING ERRCODE = '23514';
            END;
            $$
        """))
        connection.execute(text("""
            CREATE CONSTRAINT TRIGGER reject_request_commit
            AFTER INSERT OR UPDATE ON help_requests
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION reject_request_commit()
        """))
    try:
        yield
    finally:
        with engine.begin() as connection:
            connection.execute(text("DROP TRIGGER reject_request_commit ON help_requests"))
            connection.execute(text("DROP FUNCTION reject_request_commit()"))


def assert_safe_database_error(response):
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"detail": "Database unavailable. Please try again shortly."}
    assert "private-commit-detail" not in response.text


def test_failed_submission_commit_rolls_back_and_the_app_recovers(concurrent_settings, request_payload):
    engine = create_database_engine(concurrent_settings)
    try:
        with TestClient(create_app(concurrent_settings)) as client:
            with reject_commits(engine):
                response = client.post("/api/requests", json=request_payload)
                assert_safe_database_error(response)
                assert client.get("/api/requests").json()["total"] == 0
                assert client.get("/api/analytics").json()["total_requests"] == 0
                assert client.get("/health/ready").status_code == 200

            response = client.post("/api/requests", json=request_payload)
            assert response.status_code == 201
            assert client.get(response.headers["location"]).json() == response.json()
            assert client.get("/api/requests").json()["total"] == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize("action", ["claim", "start", "resolve"])
def test_failed_action_commit_preserves_the_request_and_allows_retry(
    concurrent_settings, request_payload, action
):
    engine = create_database_engine(concurrent_settings)
    actor = {"ta_name": "Alex Example"}
    try:
        with TestClient(create_app(concurrent_settings)) as client:
            record = client.post("/api/requests", json=request_payload).json()
            path = f'/api/requests/{record["id"]}'
            for setup_action in ("claim", "start", "resolve"):
                if setup_action == action:
                    break
                assert client.post(f"{path}/{setup_action}", json=actor).status_code == 200
            before = client.get(path).json()

            with reject_commits(engine):
                response = client.post(f"{path}/{action}", json=actor)
                assert_safe_database_error(response)
                assert client.get(path).json() == before
                assert client.get("/health/ready").status_code == 200

            response = client.post(f"{path}/{action}", json=actor)
            assert response.status_code == 200
            assert client.get(path).json() == response.json()
    finally:
        engine.dispose()
