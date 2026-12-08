import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import HelpRequest
from scripts import start_demo


def test_demo_startup_migrates_seeds_and_preserves_existing_records(isolated_postgres_connection):
    connection = isolated_postgres_connection
    assert start_demo.initialize_demo(connection) == 85
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        before = [(row.id, row.created_at, row.description) for row in session.scalars(select(HelpRequest).order_by(HelpRequest.id))]
    assert start_demo.initialize_demo(connection) == 0
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        after = [(row.id, row.created_at, row.description) for row in session.scalars(select(HelpRequest).order_by(HelpRequest.id))]
    assert after == before


def test_demo_startup_does_not_replace_an_existing_queue(api_client, migrated_postgres_connection, request_payload):
    record = api_client.post("/api/requests", json=request_payload).json()
    assert start_demo.initialize_demo(migrated_postgres_connection) == 0
    assert api_client.get(f'/api/requests/{record["id"]}').json() == record
    assert api_client.get("/api/analytics").json()["total_requests"] == 1


def test_failed_demo_preparation_rolls_back_schema_and_seed_rows(isolated_postgres_connection, monkeypatch):
    connection = isolated_postgres_connection

    def failed_seed(session):
        session.add(HelpRequest(student_name="Sample", assignment="Sample", issue_category="other", description="Sample"))
        session.flush()
        raise SQLAlchemyError("private-seed-detail")

    monkeypatch.setattr(start_demo, "seed_demo_data", failed_seed)
    with pytest.raises(SQLAlchemyError):
        with connection.begin_nested():
            start_demo.initialize_demo(connection)
    assert not inspect(connection).has_table("help_requests")


@pytest.mark.parametrize("demo_mode,port", [(False, "8000"), (True, "0"), (True, "65536"), (True, "invalid")])
def test_startup_rejects_unsafe_mode_or_port_before_connecting(settings, monkeypatch, capsys, demo_mode, port):
    monkeypatch.setattr(start_demo, "Settings", lambda: settings.model_copy(update={"demo_mode": demo_mode}))
    monkeypatch.setenv("PORT", port)

    def unexpected_connection(*args):
        pytest.fail("Invalid configuration must not connect to a database")

    monkeypatch.setattr(start_demo, "create_database_engine", unexpected_connection)
    assert start_demo.main() == 1
    assert "test_password" not in capsys.readouterr().out
