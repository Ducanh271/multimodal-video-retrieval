import os
import subprocess
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, call, patch
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient, Response
from psycopg.errors import SerializationFailure

from video_retrieval.database_safety import DatabaseTargetError
from video_retrieval.main import app
from video_retrieval.runtime_privileges import EFFECTIVE_PRIVILEGES, EXPECTED_PRIVILEGES
from video_retrieval.upload_settings import DEFAULT_MAX_BYTES, UploadConfigurationError
from video_retrieval.uploads import get_video_repository
from video_retrieval.video_probe import MetadataProbeError, ProbedMetadata, probe_video_metadata
from video_retrieval.video_repository import (
    CommitUncertain,
    PostgresVideoRepository,
    VideoMetadata,
)


class UploadTests(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        fixtures = cls.enterClassContext(TemporaryDirectory())
        cls.mp4 = cls.make_video(Path(fixtures) / "sample.mp4")
        cls.mov = cls.make_video(Path(fixtures) / "sample.mov")
        audio_path = Path(fixtures) / "audio.mp4"
        subprocess.run(
            [
                "ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi",
                "-i", "anullsrc", "-t", "0.2", "-c:a", "aac", str(audio_path),
            ],
            check=True,
            timeout=10,
        )
        cls.audio_mp4 = audio_path.read_bytes()

    @staticmethod
    def make_video(path: Path) -> bytes:
        subprocess.run(
            [
                "ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi",
                "-i", "color=size=16x16:rate=5", "-t", "1", "-c:v", "mpeg4", str(path),
            ],
            check=True,
            timeout=10,
        )
        return path.read_bytes()

    async def asyncSetUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())) / "originals"
        self.enterContext(patch.dict(os.environ, {
            "VIDEO_STORAGE_DIR": str(self.root),
            "VIDEO_UPLOAD_MAX_BYTES": str(len(self.mp4)),
        }))
        self.repository = Mock(spec=PostgresVideoRepository)
        self.repository.save_metadata.return_value = True
        self.repository.mark_metadata_failed.return_value = True

        async def repository_override() -> PostgresVideoRepository:
            return self.repository

        self.enterContext(patch.dict(
            app.dependency_overrides, {get_video_repository: repository_override}
        ))
        self.enterContext(patch("video_retrieval.main.audited_development_connection"))
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ))

    async def post_video(self, content: bytes, filename: str = "sample.mp4") -> Response:
        return await self.client.post(
            "/videos", files={"file": (filename, content, "application/octet-stream")}
        )

    def assert_error(self, response: Response, status: int, code: str) -> None:
        self.assertEqual(response.status_code, status)
        error = response.json()["error"]
        self.assertEqual(set(error), {"code", "message"})
        self.assertEqual(error["code"], code)
        self.assertTrue(error["message"])

    def assert_no_files(self) -> None:
        self.assertEqual(list(self.root.glob("*")), [])

    async def test_stores_exact_mp4_at_limit_regardless_of_client_name_or_mime(self) -> None:
        response = await self.post_video(self.mp4, "../../outside.txt")
        self.assertEqual(response.status_code, 201)
        video_id = UUID(response.json()["video_id"])
        filename = f"{video_id}.mp4"
        self.assertEqual(list(self.root.iterdir()), [self.root / filename])
        self.assertEqual((self.root / filename).read_bytes(), self.mp4)
        self.repository.save.assert_called_once()
        stored = self.repository.save.call_args.args[0]
        self.assertEqual(stored.id, video_id)
        self.assertEqual(stored.filename, "outside.txt")
        self.assertEqual(stored.storage_path, filename)
        self.assertIsNotNone(stored.uploaded_at.utcoffset())
        self.repository.save_metadata.assert_called_once_with(video_id, ProbedMetadata(1.0, 16, 16, 5.0))

    async def test_probes_the_original_only_after_upload_is_confirmed(self) -> None:
        def probe(path: Path) -> ProbedMetadata:
            stored = self.repository.save.call_args.args[0]
            self.repository.exists.assert_called_once_with(stored.id)
            self.assertEqual(path, self.root / stored.storage_path)
            self.assertEqual(path.read_bytes(), self.mp4)
            return probe_video_metadata(path)

        self.repository.save.side_effect = CommitUncertain()
        self.repository.exists.return_value = True
        with patch("video_retrieval.uploads.probe_video_metadata", side_effect=probe) as mocked_probe:
            response = await self.post_video(self.mp4)
        self.assertEqual(response.status_code, 201)
        mocked_probe.assert_called_once()
        self.repository.save_metadata.assert_called_once_with(
            UUID(response.json()["video_id"]), ProbedMetadata(1.0, 16, 16, 5.0)
        )

    def assert_preserved_upload(self, response: Response) -> UUID:
        self.assertEqual(response.status_code, 201)
        video_id = UUID(response.json()["video_id"])
        original = self.root / f"{video_id}.mp4"
        self.assertEqual(list(self.root.iterdir()), [original])
        self.assertEqual(original.read_bytes(), self.mp4)
        return video_id

    async def test_probe_failure_keeps_original_and_records_failure(self) -> None:
        with patch("video_retrieval.uploads.probe_video_metadata", side_effect=MetadataProbeError("timed out")):
            response = await self.post_video(self.mp4)
        video_id = self.assert_preserved_upload(response)
        self.repository.mark_metadata_failed.assert_called_once_with(video_id)
        self.repository.save_metadata.assert_not_called()

    async def test_definite_metadata_rollback_does_not_mark_probe_failure(self) -> None:
        self.repository.save_metadata.side_effect = SerializationFailure()
        response = await self.post_video(self.mp4)
        video_id = self.assert_preserved_upload(response)
        self.repository.save_metadata.assert_called_once_with(video_id, ProbedMetadata(1.0, 16, 16, 5.0))
        self.repository.status.assert_not_called()
        self.repository.mark_metadata_failed.assert_not_called()

    async def test_initial_probe_errors_do_not_start_metadata_processing(self) -> None:
        for failure, status, code in (
            (FileNotFoundError(), 500, "internal_error"),
            (subprocess.TimeoutExpired("ffprobe", 8), 422, "validation_error"),
        ):
            with self.subTest(status=status):
                with patch("video_retrieval.uploads.subprocess.run", side_effect=failure), patch(
                    "video_retrieval.uploads.probe_video_metadata"
                ) as probe:
                    response = await self.post_video(self.mp4)
                self.assert_error(response, status, code)
                probe.assert_not_called()
                self.repository.save.assert_not_called()
                self.assert_no_files()

    async def test_failure_status_write_error_preserves_the_original(self) -> None:
        self.repository.mark_metadata_failed.side_effect = SerializationFailure()
        with patch("video_retrieval.uploads.probe_video_metadata", side_effect=MetadataProbeError("timed out")):
            response = await self.post_video(self.mp4)
        self.repository.mark_metadata_failed.assert_called_once_with(self.assert_preserved_upload(response))
        self.repository.save_metadata.assert_not_called()

    async def test_uncertain_metadata_commit_reads_status_without_another_write(self) -> None:
        for status in ("metadata_ready", "uploaded", "indexed", None, OSError("offline")):
            with self.subTest(status=status):
                self.repository.reset_mock(side_effect=True)
                self.repository.save_metadata.side_effect = CommitUncertain()
                self.repository.status.side_effect = status if isinstance(status, Exception) else None
                self.repository.status.return_value = status
                response = await self.post_video(self.mp4)
                video_id = self.assert_preserved_upload(response)
                self.repository.status.assert_called_once_with(video_id)
                self.repository.save_metadata.assert_called_once()
                self.repository.mark_metadata_failed.assert_not_called()
                (self.root / f"{video_id}.mp4").unlink()

    async def test_rejects_empty_oversized_invalid_and_non_mp4_files(self) -> None:
        cases = {
            "empty": (b"", len(self.mp4)),
            "oversized": (self.mp4 + b"x", len(self.mp4)),
            "invalid": (b"not a video", len(self.mp4)),
            "mov": (self.mov, len(self.mov)),
            "audio-only": (self.audio_mp4, len(self.audio_mp4)),
        }
        for name, (content, limit) in cases.items():
            with self.subTest(case=name):
                with patch.dict(os.environ, {"VIDEO_UPLOAD_MAX_BYTES": str(limit)}):
                    async with app.router.lifespan_context(app):
                        response = await self.post_video(content)
                self.assert_error(response, 422, "validation_error")
                self.assert_no_files()
        self.repository.save.assert_not_called()

    async def test_rejects_duplicate_and_unexpected_fields(self) -> None:
        for parts in (
            [("file", ("a.mp4", self.mp4)), ("file", ("b.mp4", self.mp4))],
            [("other", ("a.mp4", self.mp4))],
            [("file", ("a.mp4", self.mp4)), ("extra", (None, "value"))],
        ):
            with self.subTest(fields=[name for name, _ in parts]):
                response = await self.client.post("/videos", files=parts)
                self.assert_error(response, 422, "validation_error")
                self.assert_no_files()
        self.repository.save.assert_not_called()

    async def test_reports_wrong_content_type_and_malformed_multipart(self) -> None:
        response = await self.client.post("/videos", json={})
        self.assert_error(response, 415, "unsupported_media_type")
        for body in (
            b"unfinished",
            b"--upload\r\nContent-Disposition: form-data",
            b'--upload\r\nContent-Disposition: form-data; name="file"; filename="a.mp4"\r\n\r\n'
            + self.mp4,
        ):
            response = await self.client.post(
                "/videos", content=body,
                headers={"Content-Type": "multipart/form-data; boundary=upload"},
            )
            self.assert_error(response, 400, "malformed_request")
        self.assert_no_files()
        self.repository.save.assert_not_called()

    async def test_enforces_limit_during_streaming_without_content_length(self) -> None:
        async def chunks() -> AsyncIterator[bytes]:
            yield b'--upload\r\nContent-Disposition: form-data; name="file"; filename="a.mp4"\r\n\r\n'
            yield self.mp4
            yield b"x"
            yield b"\r\n--upload--\r\n"

        response = await self.client.post(
            "/videos", content=chunks(),
            headers={"Content-Type": "multipart/form-data; boundary=upload"},
        )
        self.assert_error(response, 422, "validation_error")
        self.assert_no_files()
        self.repository.save.assert_not_called()

    async def test_storage_failure_does_not_insert_and_removes_staging_file(self) -> None:
        with patch("video_retrieval.uploads.os.link", side_effect=OSError("disk full")):
            response = await self.post_video(self.mp4)
        self.assert_error(response, 500, "internal_error")
        self.repository.save.assert_not_called()
        self.assert_no_files()

    async def test_definite_database_failure_removes_original_and_staging_file(self) -> None:
        self.repository.save.side_effect = RuntimeError("insert failed")
        response = await self.post_video(self.mp4)
        self.assert_error(response, 500, "internal_error")
        self.repository.exists.assert_not_called()
        self.assert_no_files()

    async def test_uncertain_commit_returns_success_when_uuid_is_found(self) -> None:
        self.repository.save.side_effect = CommitUncertain()
        self.repository.exists.return_value = True
        response = await self.post_video(self.mp4)
        self.assertEqual(response.status_code, 201)
        video_id = UUID(response.json()["video_id"])
        self.repository.exists.assert_called_once_with(video_id)
        self.assertEqual(list(self.root.iterdir()), [self.root / f"{video_id}.mp4"])

    async def test_unconfirmed_commit_preserves_original_for_reconciliation(self) -> None:
        self.repository.save.side_effect = CommitUncertain()
        for lookup_error in (None, OSError("PostgreSQL unreachable")):
            with self.subTest(lookup_error=lookup_error):
                self.repository.exists.reset_mock()
                self.repository.exists.return_value = False
                self.repository.exists.side_effect = lookup_error
                response = await self.post_video(self.mp4)
                self.assert_error(response, 500, "internal_error")
                stored = self.repository.save.call_args.args[0]
                self.repository.exists.assert_called_once_with(stored.id)
                self.repository.save_metadata.assert_not_called()
                self.repository.mark_metadata_failed.assert_not_called()
                original = self.root / stored.storage_path
                self.assertEqual(list(self.root.iterdir()), [original])
                self.assertEqual(original.read_bytes(), self.mp4)
                original.unlink()


class PostgresVideoRepositoryTests(TestCase):
    def setUp(self) -> None:
        self.repository = PostgresVideoRepository()
        self.connection = self.enterContext(patch.object(self.repository, "_connect")).return_value
        video_id = uuid4()
        self.video = VideoMetadata(video_id, "clip.mp4", f"{video_id}.mp4", datetime.now(UTC))

    def test_save_inserts_documented_columns_and_commits(self) -> None:
        self.repository.save(self.video)
        query, params = self.connection.execute.call_args.args
        self.assertIn("(id, filename, storage_path, status, uploaded_at)", query)
        self.assertEqual(params, (
            self.video.id, self.video.filename, self.video.storage_path,
            "uploaded", self.video.uploaded_at,
        ))
        self.connection.commit.assert_called_once()
        self.connection.close.assert_called_once()

    def test_definite_insert_failure_closes_without_commit(self) -> None:
        self.connection.execute.side_effect = RuntimeError("insert failed")
        with self.assertRaisesRegex(RuntimeError, "insert failed"):
            self.repository.save(self.video)
        self.connection.commit.assert_not_called()
        self.connection.close.assert_called_once()

    def test_commit_error_is_uncertain_and_closes_connection(self) -> None:
        self.connection.commit.side_effect = OSError("connection lost")
        with self.assertRaises(CommitUncertain):
            self.repository.save(self.video)
        self.connection.close.assert_called_once()

    def test_commit_serialization_failure_confirms_rollback(self) -> None:
        self.connection.commit.side_effect = SerializationFailure("serialization failure")
        with self.assertRaises(SerializationFailure):
            self.repository.save(self.video)
        self.connection.close.assert_called_once()

    def test_exists_queries_by_uuid(self) -> None:
        for result in (None, (1,)):
            self.connection.execute.return_value.fetchone.return_value = result
            self.assertEqual(self.repository.exists(self.video.id), result is not None)
            self.connection.execute.assert_called_with(
                "SELECT 1 FROM videos WHERE id = %s", (self.video.id,)
            )

    def test_metadata_columns_and_ready_status_are_written_in_one_guarded_statement(self) -> None:
        self.connection.execute.return_value.rowcount = 1
        self.assertTrue(self.repository.save_metadata(self.video.id, ProbedMetadata(1.0, 16, 16, 5.0)))
        self.connection.execute.assert_called_once()
        query, params = self.connection.execute.call_args.args
        self.assertIn("SET duration = %s, resolution = %s, fps = %s, status = 'metadata_ready'", query)
        self.assertIn("WHERE id = %s AND status IN ('uploaded', 'metadata_failed')", query)
        self.assertEqual(params, (1.0, "16x16", 5.0, self.video.id))
        self.connection.commit.assert_called_once()

    def test_probe_failure_update_changes_only_uploaded_status(self) -> None:
        self.connection.execute.return_value.rowcount = 0
        self.assertFalse(self.repository.mark_metadata_failed(self.video.id))
        query, params = self.connection.execute.call_args.args
        self.assertIn("SET status = 'metadata_failed'", query)
        self.assertIn("WHERE id = %s AND status = 'uploaded'", query)
        self.assertEqual(params, (self.video.id,))

    def test_status_queries_by_uuid(self) -> None:
        self.connection.execute.return_value.fetchone.return_value = ("uploaded",)
        self.assertEqual(self.repository.status(self.video.id), "uploaded")
        self.connection.execute.assert_called_once_with(
            "SELECT status FROM public.videos WHERE id = %s", (self.video.id,)
        )


class DatabaseTargetTests(TestCase):
    def test_development_checks_the_writing_connection(self) -> None:
        video = VideoMetadata(uuid4(), "clip.mp4", "clip.mp4", datetime.now(UTC))
        with patch.dict(os.environ, {
            "VIDEO_RETRIEVAL_DB_MODE": "development",
            "POSTGRES_DB": "video_retrieval_dev",
            "POSTGRES_USER": "video_retrieval_dev_app",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": "5433",
            "PGHOSTADDR": "127.0.0.1",
            "POSTGRES_PASSWORD": "test-only",
        }), patch("psycopg.connect") as connect:
            connection = connect.return_value
            connection.execute.return_value.fetchone.side_effect = [
                ("video_retrieval_dev",), ("video_retrieval_dev_app",),
            ]
            PostgresVideoRepository().save(video)
            self.assertEqual(connect.call_args.kwargs["dbname"], "video_retrieval_dev")
            self.assertEqual(connect.call_args.kwargs["host"], "127.0.0.1")
            self.assertEqual(connect.call_args.kwargs["hostaddr"], "127.0.0.1")
            self.assertEqual(connect.call_args.kwargs["port"], "5433")
            self.assertEqual(connection.execute.call_args_list[:2], [
                call("SELECT current_database()"), call("SELECT current_user"),
            ])
            self.assertIn("INSERT INTO videos", connection.execute.call_args.args[0])
            connection.commit.assert_called_once()

    def assert_development_rejects_endpoint_before_writing(self, setting: str, value: str) -> None:
        video = VideoMetadata(uuid4(), "clip.mp4", "clip.mp4", datetime.now(UTC))
        settings = {
            "VIDEO_RETRIEVAL_DB_MODE": "development",
            "POSTGRES_DB": "video_retrieval_dev",
            "POSTGRES_USER": "video_retrieval_dev_app",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": "5433",
            "PGHOSTADDR": "127.0.0.1",
            "POSTGRES_PASSWORD": "test-only",
        }
        settings[setting] = value
        with patch.dict(os.environ, settings), patch("psycopg.connect") as connect:
            with self.assertRaisesRegex(DatabaseTargetError, "127.0.0.1:5433"):
                PostgresVideoRepository().save(video)
            connect.assert_not_called()

    def test_development_rejects_legacy_port_before_connecting(self) -> None:
        self.assert_development_rejects_endpoint_before_writing("POSTGRES_PORT", "5432")

    def test_development_rejects_another_host_before_connecting(self) -> None:
        self.assert_development_rejects_endpoint_before_writing("POSTGRES_HOST", "other.example")

    def test_development_rejects_a_libpq_hostaddr_override(self) -> None:
        self.assert_development_rejects_endpoint_before_writing("PGHOSTADDR", "192.0.2.9")

    def test_development_rejects_bootstrap_role_before_connecting(self) -> None:
        with patch.dict(os.environ, {
            "VIDEO_RETRIEVAL_DB_MODE": "development",
            "POSTGRES_DB": "video_retrieval_dev",
            "POSTGRES_USER": "video_retrieval_dev_admin",
        }), patch("psycopg.connect") as connect:
            with self.assertRaises(DatabaseTargetError):
                PostgresVideoRepository()._connect()
            connect.assert_not_called()

    def test_unknown_database_is_rejected_before_an_insert(self) -> None:
        video = VideoMetadata(uuid4(), "clip.mp4", "clip.mp4", datetime.now(UTC))
        with patch.dict(os.environ, {
            "VIDEO_RETRIEVAL_DB_MODE": "development",
            "POSTGRES_DB": "another_database",
        }), patch("psycopg.connect") as connect:
            with self.assertRaises(DatabaseTargetError):
                PostgresVideoRepository().save(video)
            connect.assert_not_called()

    def test_rejects_mismatched_database_before_connecting(self) -> None:
        for mode, database in (
            ("development", "video_retrieval"),
            ("development", "video_retrieval_migration_test"),
            ("integration-test", "video_retrieval_dev"),
        ):
            with self.subTest(mode=mode, database=database):
                with patch.dict(os.environ, {
                    "VIDEO_RETRIEVAL_DB_MODE": mode,
                    "POSTGRES_DB": database,
                }), patch("psycopg.connect") as connect:
                    with self.assertRaises(DatabaseTargetError):
                        PostgresVideoRepository()._connect()
                    connect.assert_not_called()

    def test_rejects_unexpected_connected_database_before_insert(self) -> None:
        video = VideoMetadata(uuid4(), "clip.mp4", "clip.mp4", datetime.now(UTC))
        with patch.dict(os.environ, {
            "VIDEO_RETRIEVAL_DB_MODE": "development",
            "POSTGRES_DB": "video_retrieval_dev",
            "POSTGRES_USER": "video_retrieval_dev_app",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": "5433",
            "PGHOSTADDR": "127.0.0.1",
            "POSTGRES_PASSWORD": "test-only",
        }), patch("psycopg.connect") as connect:
            connection = connect.return_value
            connection.execute.return_value.fetchone.return_value = ("video_retrieval",)
            with self.assertRaises(DatabaseTargetError):
                PostgresVideoRepository().save(video)
            connection.execute.assert_called_once_with("SELECT current_database()")
            connection.commit.assert_not_called()
            connection.close.assert_called_once()

    def test_integration_checks_the_writing_connection(self) -> None:
        video = VideoMetadata(uuid4(), "clip.mp4", "clip.mp4", datetime.now(UTC))
        with patch.dict(os.environ, {
            "VIDEO_RETRIEVAL_DB_MODE": "integration-test",
            "POSTGRES_DB": "video_retrieval_migration_test",
            "POSTGRES_HOST": "integration.example",
            "POSTGRES_PORT": "5544",
            "POSTGRES_PASSWORD": "test-only",
        }), patch("psycopg.connect") as connect:
            connection = connect.return_value
            connection.execute.return_value.fetchone.return_value = ("video_retrieval_migration_test",)
            PostgresVideoRepository().save(video)
            self.assertEqual(connect.call_args.kwargs["host"], "integration.example")
            self.assertEqual(connect.call_args.kwargs["port"], "5544")
            self.assertEqual(connection.execute.call_args_list[0], call("SELECT current_database()"))
            self.assertIn("INSERT INTO videos", connection.execute.call_args.args[0])
            connection.commit.assert_called_once()


class UploadStartupTests(IsolatedAsyncioTestCase):
    async def test_unexpected_delete_privilege_fails_asgi_startup(self) -> None:
        settings = {
            "VIDEO_RETRIEVAL_DB_MODE": "development",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": "5433",
            "PGHOSTADDR": "127.0.0.1",
            "POSTGRES_PASSWORD": "test-only",
        }
        responses = {
            "SELECT current_database()": Mock(fetchone=Mock(return_value=("video_retrieval_dev",))),
            "SELECT current_user": Mock(fetchone=Mock(return_value=("video_retrieval_dev_app",))),
            EFFECTIVE_PRIVILEGES: Mock(fetchall=Mock(return_value=[
                *EXPECTED_PRIVILEGES, ("table", "public.videos", "DELETE"),
            ])),
        }
        receive = AsyncMock(side_effect=[{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}])
        send = AsyncMock()
        with patch.dict(os.environ, settings, clear=True), patch("psycopg.connect") as connect:
            connection = connect.return_value

            def execute(statement: str) -> Mock:
                self.assertIs(connection.read_only, True)
                return responses[statement]

            connection.execute.side_effect = execute
            with self.assertRaisesRegex(DatabaseTargetError, "unexpected DELETE on table public.videos"):
                await app({"type": "lifespan", "state": {}}, receive, send)
            self.assertEqual(connect.call_args.kwargs["hostaddr"], "127.0.0.1")
            self.assertEqual(connect.call_args.kwargs["port"], "5433")
            self.assertEqual(connection.execute.call_args_list, [call(query) for query in responses])
            connection.commit.assert_not_called()
            connection.close.assert_called_once()
        self.assertEqual([event.args[0]["type"] for event in send.await_args_list], ["lifespan.startup.failed"])

    async def test_integration_startup_does_not_connect_for_development_audit(self) -> None:
        with patch.dict(os.environ, {
            "VIDEO_RETRIEVAL_DB_MODE": "integration-test",
            "POSTGRES_HOST": "integration.example",
            "POSTGRES_PORT": "5544",
            "VIDEO_UPLOAD_MAX_BYTES": "4096",
        }), patch("psycopg.connect") as connect:
            async with app.router.lifespan_context(app):
                self.assertEqual(app.state.upload_max_bytes, 4096)
            connect.assert_not_called()

    async def test_invalid_development_endpoint_fails_startup(self) -> None:
        with patch.dict(os.environ, {
            "VIDEO_RETRIEVAL_DB_MODE": "development",
            "POSTGRES_HOST": "127.0.0.1",
            "PGHOSTADDR": "127.0.0.1",
            "POSTGRES_PORT": "5432",
        }), patch("psycopg.connect") as connect:
            with self.assertRaisesRegex(DatabaseTargetError, "127.0.0.1:5433"):
                async with app.router.lifespan_context(app):
                    self.fail("An invalid endpoint allowed startup")
            connect.assert_not_called()

    async def assert_invalid_limit(self, value: str) -> None:
        with patch.dict(os.environ, {"VIDEO_UPLOAD_MAX_BYTES": value}), patch("psycopg.connect") as connect:
            with self.assertRaisesRegex(UploadConfigurationError, r"^VIDEO_UPLOAD_MAX_BYTES must be a positive integer\.$"):
                async with app.router.lifespan_context(app):
                    self.fail("Invalid configuration allowed startup")
            connect.assert_not_called()

    async def test_valid_limit_is_saved_at_startup(self) -> None:
        with patch.dict(os.environ, {"VIDEO_UPLOAD_MAX_BYTES": "4096"}), patch(
            "video_retrieval.main.audited_development_connection"
        ):
            async with app.router.lifespan_context(app):
                self.assertEqual(app.state.upload_max_bytes, 4096)

    async def test_zero_fails_startup(self) -> None:
        await self.assert_invalid_limit("0")

    async def test_negative_fails_startup(self) -> None:
        await self.assert_invalid_limit("-1")

    async def test_nonnumeric_fails_startup(self) -> None:
        await self.assert_invalid_limit("invalid")

    async def test_missing_limit_uses_default(self) -> None:
        with patch.dict(os.environ), patch("video_retrieval.main.audited_development_connection"):
            os.environ.pop("VIDEO_UPLOAD_MAX_BYTES", None)
            async with app.router.lifespan_context(app):
                self.assertEqual(app.state.upload_max_bytes, DEFAULT_MAX_BYTES)
                self.assertEqual(app.state.upload_max_bytes, 104857600)
