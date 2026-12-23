"""PostgreSQL persistence for uploaded videos."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from os import environ
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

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

        return connect(
            host=environ.get("POSTGRES_HOST", "127.0.0.1"),
            port=environ.get("POSTGRES_PORT", "5432"),
            dbname=environ.get("POSTGRES_DB", "video_retrieval"),
            user=environ.get("POSTGRES_USER", "video_retrieval"),
            password=environ["POSTGRES_PASSWORD"],
            connect_timeout=5,
        )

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
