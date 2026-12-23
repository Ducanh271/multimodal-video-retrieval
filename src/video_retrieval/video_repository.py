"""PostgreSQL persistence for uploaded videos."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from os import environ
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from .database_safety import (
    DEVELOPMENT_HOST,
    DEVELOPMENT_PORT,
    DEVELOPMENT_RUNTIME_ROLE,
    DatabaseTargetError,
    check_development_endpoint,
    database_for_mode,
    require_database,
    require_role,
)

if TYPE_CHECKING:
    from psycopg import Connection


@dataclass(frozen=True)
class VideoMetadata:
    id: UUID
    filename: str
    storage_path: str
    uploaded_at: datetime


class CommitUncertain(RuntimeError):
    """The insert was sent, but its commit could not be confirmed."""


class VideoRepository(Protocol):
    def save(self, video: VideoMetadata) -> None: ...

    def exists(self, video_id: UUID) -> bool: ...


class PostgresVideoRepository:
    def _connect(self) -> "Connection":
        from psycopg import connect

        mode = environ.get("VIDEO_RETRIEVAL_DB_MODE", "development")
        target = database_for_mode(mode, environ.get("POSTGRES_DB"))
        development = mode == "development"
        user = environ.get("POSTGRES_USER", DEVELOPMENT_RUNTIME_ROLE if development else "video_retrieval")
        if development and user != DEVELOPMENT_RUNTIME_ROLE:
            raise DatabaseTargetError(f"Development mode requires POSTGRES_USER={DEVELOPMENT_RUNTIME_ROLE}.")
        if development:
            check_development_endpoint(environ)
            endpoint = {"host": DEVELOPMENT_HOST, "hostaddr": DEVELOPMENT_HOST, "port": DEVELOPMENT_PORT}
        else:
            endpoint = {
                "host": environ.get("POSTGRES_HOST", "127.0.0.1"),
                "port": environ.get("POSTGRES_PORT", "5432"),
            }
        connection = connect(
            **endpoint,
            dbname=target,
            user=user,
            password=environ["POSTGRES_PASSWORD"],
            connect_timeout=5,
        )
        try:
            require_database(connection, target)
            if development:
                require_role(connection, DEVELOPMENT_RUNTIME_ROLE)
        except BaseException:
            connection.close()
            raise
        return connection

    def save(self, video: VideoMetadata) -> None:
        commit_started = False
        try:
            with closing(self._connect()) as connection:
                connection.execute(
                    """
                    INSERT INTO videos (id, filename, storage_path, status, uploaded_at)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (video.id, video.filename, video.storage_path, "uploaded", video.uploaded_at),
                )
                commit_started = True
                connection.commit()
        except Exception as error:
            # PostgreSQL's serialization failure confirms that the transaction rolled back.
            if commit_started and getattr(error, "sqlstate", None) != "40001":
                raise CommitUncertain("Could not confirm video insert") from error
            raise

    def exists(self, video_id: UUID) -> bool:
        with closing(self._connect()) as connection:
            result = connection.execute(
                "SELECT 1 FROM videos WHERE id = %s", (video_id,)
            ).fetchone()
        return result is not None
