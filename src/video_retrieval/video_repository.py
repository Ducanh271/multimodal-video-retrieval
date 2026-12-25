"""PostgreSQL persistence for uploaded videos."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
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
from .video_probe import ProbedMetadata

if TYPE_CHECKING:
    from psycopg import Connection


@dataclass(frozen=True)
class VideoMetadata:
    id: UUID
    filename: str
    storage_path: str
    uploaded_at: datetime


class CommitUncertain(RuntimeError):
    """The write was sent, but its commit could not be confirmed."""


class VideoRepository(Protocol):
    def save(self, video: VideoMetadata) -> None: ...

    def exists(self, video_id: UUID) -> bool: ...

    def save_metadata(self, video_id: UUID, metadata: ProbedMetadata) -> bool: ...

    def mark_metadata_failed(self, video_id: UUID) -> bool: ...

    def status(self, video_id: UUID) -> str | None: ...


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

    @contextmanager
    def _write_transaction(self) -> Iterator["Connection"]:
        commit_started = False
        try:
            with closing(self._connect()) as connection:
                yield connection
                commit_started = True
                connection.commit()
        except Exception as error:
            sqlstate = getattr(error, "sqlstate", None) or ""
            # Constraint violations, serialization failures and deadlocks abort the transaction.
            rolled_back = sqlstate.startswith("23") or sqlstate in {"40001", "40P01"}
            if commit_started and not rolled_back:
                raise CommitUncertain("Could not confirm video write") from error
            raise

    def save(self, video: VideoMetadata) -> None:
        with self._write_transaction() as connection:
            connection.execute(
                """
                INSERT INTO videos (id, filename, storage_path, status, uploaded_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (video.id, video.filename, video.storage_path, "uploaded", video.uploaded_at),
            )

    def save_metadata(self, video_id: UUID, metadata: ProbedMetadata) -> bool:
        with self._write_transaction() as connection:
            result = connection.execute(
                """
                UPDATE public.videos
                SET duration = %s, resolution = %s, fps = %s, status = 'metadata_ready'
                WHERE id = %s AND status IN ('uploaded', 'metadata_failed')
                """,
                (metadata.duration, metadata.resolution, metadata.fps, video_id),
            )
            return result.rowcount == 1

    def mark_metadata_failed(self, video_id: UUID) -> bool:
        with self._write_transaction() as connection:
            result = connection.execute(
                """
                UPDATE public.videos SET status = 'metadata_failed'
                WHERE id = %s AND status = 'uploaded'
                """,
                (video_id,),
            )
            return result.rowcount == 1

    def status(self, video_id: UUID) -> str | None:
        with closing(self._connect()) as connection:
            result = connection.execute(
                "SELECT status FROM public.videos WHERE id = %s", (video_id,)
            ).fetchone()
        return result[0] if result is not None else None

    def exists(self, video_id: UUID) -> bool:
        with closing(self._connect()) as connection:
            result = connection.execute(
                "SELECT 1 FROM videos WHERE id = %s", (video_id,)
            ).fetchone()
        return result is not None
