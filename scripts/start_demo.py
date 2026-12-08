"""Prepare a dedicated fictional-data database and serve the read-only demo."""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.util import CommandError
from sqlalchemy import Connection, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
import uvicorn

from app.config import Settings
from app.database import create_database_engine
from app.models import HelpRequest
from scripts.seed_demo import seed_demo_data


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def safe_startup_reason(error: Exception) -> str:
    """Classify failures without printing driver messages, URLs, or submitted data."""
    if isinstance(error, CommandError):
        return "migration configuration failed"
    message = str(getattr(error, "orig", error)).lower()
    for phrases, reason in (
        (("password authentication failed", "authentication failed"), "database authentication failed"),
        (("permission denied",), "database permissions are insufficient"),
        (("could not translate host name", "name or service not known", "could not resolve"), "database hostname could not be resolved"),
        (("lock timeout",), "database is busy with another transaction"),
        (("timeout", "timed out"), "database connection timed out"),
        (("ssl", "certificate", "channel binding"), "database TLS connection failed"),
        (("connection refused",), "database server refused the connection"),
    ):
        if any(phrase in message for phrase in phrases):
            return reason
    return "database initialization failed"


def initialize_demo(connection: Connection) -> int:
    """Run inside the caller's transaction; repeated starts preserve existing rows."""
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    # Serialize migration and seeding if two deploys start against the same database.
    connection.execute(text("SELECT pg_advisory_xact_lock(1842067331)"))
    config = Config(PROJECT_ROOT / "alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        with session.begin():
            if session.scalar(select(HelpRequest.id).limit(1)) is None:
                return seed_demo_data(session)
    return 0


def main() -> int:
    try:
        settings = Settings()
        if not settings.demo_mode:
            print("Demo startup requires DEMO_MODE=true and a dedicated fictional-data database.")
            return 1
        port = int(os.environ.get("PORT", "8000"))
        if not 1 <= port <= 65535:
            raise ValueError("Invalid port")
    except ValueError:
        print("Invalid demo configuration. Check DATABASE_URL, DEMO_MODE, and PORT (1-65535).")
        return 1

    engine = create_database_engine(settings)
    try:
        with engine.begin() as connection:
            count = initialize_demo(connection)
    except (SQLAlchemyError, CommandError, ValueError) as error:
        print(f"Demo preparation failed: {safe_startup_reason(error)}. Check database access and migrations before retrying.", flush=True)
        return 1
    finally:
        engine.dispose()

    print(f"Demo database ready; added {count} fictional requests.", flush=True)
    uvicorn.run("app.main:create_app", factory=True, host="0.0.0.0", port=port, server_header=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
