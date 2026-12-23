"""Database identity checks for development and integration tests."""

from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from psycopg import Connection

DEVELOPMENT_DB = "video_retrieval_dev"
DEVELOPMENT_RUNTIME_ROLE = "video_retrieval_dev_app"
DEVELOPMENT_HOST = "127.0.0.1"
DEVELOPMENT_PORT = "5433"
INTEGRATION_TEST_DB = "video_retrieval_migration_test"
DATABASES_BY_MODE = {"development": DEVELOPMENT_DB, "integration-test": INTEGRATION_TEST_DB}


class DatabaseTargetError(RuntimeError):
    """The database does not match the operation's purpose."""


def check_development_endpoint(settings: Mapping[str, str]) -> None:
    host = settings.get("POSTGRES_HOST", DEVELOPMENT_HOST)
    port = settings.get("POSTGRES_PORT", DEVELOPMENT_PORT)
    address = settings.get("PGHOSTADDR", DEVELOPMENT_HOST)
    if (host, port, address) != (DEVELOPMENT_HOST, DEVELOPMENT_PORT, DEVELOPMENT_HOST):
        raise DatabaseTargetError(
            f"Development mode requires PostgreSQL at {DEVELOPMENT_HOST}:{DEVELOPMENT_PORT}."
        )


def database_for_mode(mode: str, requested: str | None) -> str:
    expected = DATABASES_BY_MODE.get(mode)
    if expected is None:
        raise DatabaseTargetError("Use development or integration-test as VIDEO_RETRIEVAL_DB_MODE.")
    if requested is not None and requested != expected:
        raise DatabaseTargetError(f"Database mode {mode} requires POSTGRES_DB={expected}.")
    return expected


def require_database(connection: "Connection", expected: str) -> None:
    if connection.execute("SELECT current_database()").fetchone() != (expected,):
        raise DatabaseTargetError(f"Connected database does not match the required database {expected}.")


def require_role(connection: "Connection", expected: str) -> None:
    if connection.execute("SELECT current_user").fetchone() != (expected,):
        raise DatabaseTargetError(f"Connected role does not match the required role {expected}.")
