"""Opt-in integration tests using a disposable development PostgreSQL instance."""

import os
import subprocess
from contextlib import closing
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from psycopg.errors import InsufficientPrivilege, SerializationFailure

from video_retrieval.database_safety import DEVELOPMENT_DB, DEVELOPMENT_HOST, DEVELOPMENT_RUNTIME_ROLE
from video_retrieval.local_dev import BOOTSTRAP_USER, connect, init_database, require_identity
from video_retrieval.main import app
from video_retrieval.video_probe import MetadataProbeError, ProbedMetadata
from video_retrieval.video_repository import PostgresVideoRepository

ROOT = Path(__file__).resolve().parents[1]


@skipUnless(os.environ.get("RUN_METADATA_POSTGRES_TESTS") == "1", "requires opt-in Docker Compose")
class MetadataPostgresTests(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        directory = Path(cls.enterClassContext(TemporaryDirectory()))
        project = f"video-retrieval-m104-{uuid4().hex}"
        override = directory / "compose.test.yaml"
        override.write_text(
            "services:\n"
            "  postgres-dev:\n"
            '    ports: !override ["127.0.0.1::5432"]\n'
            "volumes:\n"
            "  postgres_dev_data:\n"
            f"    name: {project}-pgdata\n",
            encoding="utf-8",
        )
        bootstrap_password, runtime_password = token_urlsafe(24), token_urlsafe(24)
        env = os.environ | {
            "DEV_POSTGRES_BOOTSTRAP_PASSWORD": bootstrap_password,
            "DEV_POSTGRES_RUNTIME_PASSWORD": runtime_password,
            "VIDEO_UPLOAD_MAX_BYTES": "104857600",
        }
        compose = [
            "docker", "compose", "--env-file", os.devnull, "--project-name", project,
            "-f", str(ROOT / "compose.dev.yaml"), "-f", str(override),
        ]

        def compose_run(*args: str) -> str:
            result = subprocess.run(compose + list(args), env=env, capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise RuntimeError(f"Disposable PostgreSQL Compose command {args[0]} failed")
            return result.stdout.strip()

        cls.addClassCleanup(compose_run, "down", "--volumes")
        compose_run("up", "-d", "--wait", "--wait-timeout", "40", "postgres-dev")
        host, port = compose_run("port", "postgres-dev", "5432").rsplit(":", 1)
        if host != DEVELOPMENT_HOST or not port.isdigit() or int(port) <= 5433:
            raise RuntimeError("Disposable PostgreSQL must use a separate loopback port")
        for module, attribute in (
            ("database_safety", "DEVELOPMENT_PORT"), ("local_dev", "PORT"),
            ("runtime_privileges", "DEVELOPMENT_PORT"), ("video_repository", "DEVELOPMENT_PORT"),
        ):
            cls.enterClassContext(patch(f"video_retrieval.{module}.{attribute}", port))
        init_database(bootstrap_password, runtime_password)
        init_database(bootstrap_password, runtime_password)
        cls.settings = {
            "VIDEO_RETRIEVAL_DB_MODE": "development",
            "POSTGRES_HOST": host,
            "PGHOSTADDR": host,
            "POSTGRES_PORT": port,
            "POSTGRES_DB": DEVELOPMENT_DB,
            "POSTGRES_USER": DEVELOPMENT_RUNTIME_ROLE,
            "POSTGRES_PASSWORD": runtime_password,
            "VIDEO_UPLOAD_MAX_BYTES": "104857600",
        }
        cls.bootstrap_password = bootstrap_password
        clip = directory / "clip.mp4"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "color=size=16x16:rate=5",
             "-t", "1", "-c:v", "mpeg4", str(clip)],
            check=True,
            timeout=10,
        )
        cls.clip = clip.read_bytes()

    async def asyncSetUp(self) -> None:
        self.storage = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, self.settings | {"VIDEO_STORAGE_DIR": str(self.storage)}))
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver",
        ))

    async def upload(self) -> UUID:
        response = await self.client.post("/videos", files={"file": ("clip.mp4", self.clip, "video/mp4")})
        self.assertEqual(response.status_code, 201)
        video_id = UUID(response.json()["video_id"])
        path = self.storage / f"{video_id}.mp4"
        self.assertTrue(path.is_file())
        self.assertEqual(path.read_bytes(), self.clip)
        return video_id

    def assert_stored(self, video_id: UUID, expected: tuple) -> None:
        with closing(PostgresVideoRepository()._connect()) as connection:
            row = connection.execute(
                "SELECT status, duration, resolution, fps FROM public.videos WHERE id = %s", (video_id,),
            ).fetchone()
            self.assertEqual(row, expected)

    async def test_upload_persists_metadata_and_runtime_privileges_are_restricted(self) -> None:
        video_id = await self.upload()
        self.assert_stored(video_id, ("metadata_ready", 1.0, "16x16", 5.0))
        with closing(PostgresVideoRepository()._connect()) as connection:
            actual = connection.execute("""
                SELECT attname FROM pg_attribute
                WHERE attrelid = 'public.videos'::regclass AND attnum > 0 AND NOT attisdropped
                  AND has_column_privilege(attrelid, attnum, 'UPDATE')
                """).fetchall()
            self.assertEqual({name for name, in actual}, {"duration", "resolution", "fps", "status"})
            self.assertEqual(connection.execute(
                "SELECT has_table_privilege('public.videos', 'UPDATE')"
            ).fetchone(), (False,))
            with self.assertRaises(InsufficientPrivilege):
                connection.execute("UPDATE public.videos SET filename = 'changed' WHERE id = %s", (video_id,))

    async def test_probe_failure_preserves_file_and_cannot_change_indexed_row(self) -> None:
        with patch("video_retrieval.uploads.probe_video_metadata", side_effect=MetadataProbeError("timed out")):
            video_id = await self.upload()
        self.assert_stored(video_id, ("metadata_failed", None, None, None))
        with connect(DEVELOPMENT_DB, BOOTSTRAP_USER, self.bootstrap_password) as connection:
            require_identity(connection, DEVELOPMENT_DB, BOOTSTRAP_USER)
            connection.execute(
                "UPDATE public.videos SET status = 'indexed', duration = 1, resolution = '16x16', fps = 5 "
                "WHERE id = %s", (video_id,),
            )
        repository = PostgresVideoRepository()
        self.assertFalse(repository.mark_metadata_failed(video_id))
        self.assertFalse(repository.save_metadata(video_id, ProbedMetadata(2.0, 32, 32, 10.0)))
        self.assert_stored(video_id, ("indexed", 1.0, "16x16", 5.0))

    async def test_metadata_rollback_and_uncertain_commit_preserve_upload(self) -> None:
        save_metadata = PostgresVideoRepository.save_metadata

        for committed in (False, True):
            with self.subTest(committed=committed):
                def save_with_commit_error(
                    repository: PostgresVideoRepository, video_id: UUID, metadata: ProbedMetadata
                ) -> bool:
                    connection = repository._connect()
                    wrapped = Mock(wraps=connection)

                    def commit() -> None:
                        if committed:
                            connection.commit()
                            raise OSError("commit acknowledgment lost")
                        connection.rollback()
                        raise SerializationFailure("transaction rolled back")

                    wrapped.commit.side_effect = commit
                    with patch.object(repository, "_connect", return_value=wrapped):
                        return save_metadata(repository, video_id, metadata)

                with patch.object(PostgresVideoRepository, "save_metadata", save_with_commit_error):
                    video_id = await self.upload()
                expected = ("metadata_ready", 1.0, "16x16", 5.0) if committed else ("uploaded", None, None, None)
                self.assert_stored(video_id, expected)
