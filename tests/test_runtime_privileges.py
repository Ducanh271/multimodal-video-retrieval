from unittest import TestCase
from unittest.mock import Mock, patch

from video_retrieval.database_safety import DatabaseTargetError
from video_retrieval.local_dev import check_runtime, init_database
from video_retrieval.runtime_privileges import EFFECTIVE_PRIVILEGES


class RuntimePrivilegeTests(TestCase):
    def runtime_connection(
        self, *extra: tuple[str, str, str], missing: tuple[str, str, str] | None = None
    ) -> Mock:
        database, role, privileges = Mock(), Mock(), Mock()
        database.fetchone.return_value = ("video_retrieval_dev",)
        role.fetchone.return_value = ("video_retrieval_dev_app",)
        # PostgreSQL's has_* functions report effective rows regardless of grant source.
        expected = [
            ("database", "video_retrieval_dev", "CONNECT"),
            ("schema", "public", "USAGE"),
            ("table", "public.videos", "SELECT"),
            ("table", "public.videos", "INSERT"),
            ("table", "public.schema_migrations", "SELECT"),
            ("column", "public.videos.duration", "UPDATE"),
            ("column", "public.videos.resolution", "UPDATE"),
            ("column", "public.videos.fps", "UPDATE"),
            ("column", "public.videos.status", "UPDATE"),
            *extra,
        ]
        privileges.fetchall.return_value = [grant for grant in expected if grant != missing]
        connection = Mock()
        connection.execute.side_effect = [database, role, privileges]
        return connection

    def assert_privilege_rejected(self, kind: str, name: str, privilege: str) -> None:
        connection = self.runtime_connection((kind, name, privilege))
        with self.assertRaises(DatabaseTargetError) as error:
            check_runtime(connection)
        self.assertIn(f"{privilege} on {kind} {name}", str(error.exception))

    def test_expected_effective_privileges_pass(self) -> None:
        connection = self.runtime_connection()
        check_runtime(connection)
        connection.execute.assert_called_with(EFFECTIVE_PRIVILEGES)

    def test_rejects_table_update(self) -> None:
        self.assert_privilege_rejected("table", "public.videos", "UPDATE")

    def test_rejects_table_delete(self) -> None:
        self.assert_privilege_rejected("table", "public.videos", "DELETE")

    def test_rejects_schema_create(self) -> None:
        self.assert_privilege_rejected("schema", "public", "CREATE")

    def test_rejects_effective_table_privilege_from_public(self) -> None:
        self.assert_privilege_rejected("table", "public.videos", "TRUNCATE")

    def test_rejects_effective_privilege_from_role_membership(self) -> None:
        self.assert_privilege_rejected("table", "public.segments", "SELECT")

    def test_rejects_access_to_an_unapproved_table(self) -> None:
        self.assert_privilege_rejected("table", "custom.extra_table", "SELECT")

    def test_rejects_unapproved_column_update(self) -> None:
        self.assert_privilege_rejected("column", "public.videos.filename", "UPDATE")

    def test_rejects_missing_metadata_column_update(self) -> None:
        connection = self.runtime_connection(missing=("column", "public.videos.duration", "UPDATE"))
        with self.assertRaisesRegex(DatabaseTargetError, "missing UPDATE on column public.videos.duration"):
            check_runtime(connection)

    def test_rejects_metadata_update_with_grant_option(self) -> None:
        self.assert_privilege_rejected("column", "public.videos.duration", "UPDATE WITH GRANT OPTION")

    def test_rejects_sequence_usage(self) -> None:
        self.assert_privilege_rejected("sequence", "public.new_ids", "USAGE")

    def test_rejects_connect_to_another_database(self) -> None:
        self.assert_privilege_rejected("database", "postgres", "CONNECT")

    def test_rejects_a_grant_option_on_an_allowed_privilege(self) -> None:
        self.assert_privilege_rejected("table", "public.videos", "INSERT WITH GRANT OPTION")

    def test_repeat_setup_reports_drift_without_writing_acl(self) -> None:
        maintenance = Mock()
        database, role, lock, runtime_exists = Mock(), Mock(), Mock(), Mock()
        database.fetchone.return_value = ("postgres",)
        role.fetchone.return_value = ("video_retrieval_dev_admin",)
        runtime_exists.fetchone.return_value = (1,)
        maintenance.execute.side_effect = [database, role, lock, runtime_exists]
        runtime = self.runtime_connection(("table", "public.videos", "DELETE"))
        with patch("video_retrieval.local_dev.connect", side_effect=[maintenance, runtime]) as connect:
            with self.assertRaisesRegex(DatabaseTargetError, "DELETE on table public.videos"):
                init_database("mock-bootstrap", "mock-runtime")
        self.assertEqual(connect.call_count, 2)
        self.assertTrue(runtime.read_only)
        for connection in (maintenance, runtime):
            self.assertTrue(all(call.args[0].lstrip().startswith(("SELECT", "WITH"))
                                for call in connection.execute.call_args_list))
