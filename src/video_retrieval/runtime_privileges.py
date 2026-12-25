"""Check PostgreSQL privileges as seen by the development runtime role."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
from typing import TYPE_CHECKING

from .database_safety import (
    DEVELOPMENT_DB,
    DEVELOPMENT_HOST,
    DEVELOPMENT_PORT,
    DEVELOPMENT_RUNTIME_ROLE,
    DatabaseTargetError,
    require_database,
    require_role,
)

if TYPE_CHECKING:
    from psycopg import Connection

EXPECTED_PRIVILEGES = {
    ("database", DEVELOPMENT_DB, "CONNECT"),
    ("schema", "public", "USAGE"),
    ("table", "public.videos", "SELECT"),
    ("table", "public.videos", "INSERT"),
    ("table", "public.schema_migrations", "SELECT"),
    ("column", "public.videos.duration", "UPDATE"),
    ("column", "public.videos.resolution", "UPDATE"),
    ("column", "public.videos.fps", "UPDATE"),
    ("column", "public.videos.status", "UPDATE"),
}

# The has_* functions include PUBLIC and inherited grants. Built-in catalog
# objects are outside the application policy. Discover objects in all user schemas.
EFFECTIVE_PRIVILEGES = """
WITH schemas AS (
    SELECT oid, nspname FROM pg_catalog.pg_namespace
    WHERE left(nspname, 3) <> 'pg_' AND nspname <> 'information_schema'
), relations AS (
    SELECT c.oid, c.relkind, pg_catalog.format('%I.%I', s.nspname, c.relname) AS object_name
    FROM pg_catalog.pg_class c JOIN schemas s ON s.oid = c.relnamespace
    WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
), tables AS MATERIALIZED (
    SELECT * FROM relations WHERE relkind <> 'S'
), sequences AS MATERIALIZED (
    SELECT * FROM relations WHERE relkind = 'S'
), options(suffix) AS (
    VALUES (''), (' WITH GRANT OPTION')
)
SELECT 'database', pg_catalog.quote_ident(d.datname), p.name || o.suffix
FROM pg_catalog.pg_database d
CROSS JOIN (VALUES ('CONNECT'), ('CREATE'), ('TEMPORARY')) AS p(name)
CROSS JOIN options o
WHERE pg_catalog.has_database_privilege(d.oid, p.name || o.suffix)
UNION ALL
SELECT 'schema', pg_catalog.quote_ident(s.nspname), p.name || o.suffix
FROM schemas s
CROSS JOIN (VALUES ('USAGE'), ('CREATE')) AS p(name)
CROSS JOIN options o
WHERE pg_catalog.has_schema_privilege(s.oid, p.name || o.suffix)
UNION ALL
SELECT 'table', r.object_name, p.name || o.suffix
FROM tables r
CROSS JOIN (VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'), ('TRUNCATE'),
                   ('REFERENCES'), ('TRIGGER'), ('MAINTAIN')) AS p(name)
CROSS JOIN options o
WHERE pg_catalog.has_table_privilege(r.oid, p.name || o.suffix)
UNION ALL
SELECT 'column', pg_catalog.format('%s.%I', r.object_name, a.attname), p.name || o.suffix
FROM tables r JOIN pg_catalog.pg_attribute a ON a.attrelid = r.oid
CROSS JOIN (VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('REFERENCES')) AS p(name)
CROSS JOIN options o
WHERE a.attnum > 0 AND NOT a.attisdropped
  AND pg_catalog.has_column_privilege(r.oid, a.attnum, p.name || o.suffix)
  AND NOT pg_catalog.has_table_privilege(r.oid, p.name || o.suffix)
UNION ALL
SELECT 'sequence', r.object_name, p.name || o.suffix
FROM sequences r
CROSS JOIN (VALUES ('USAGE'), ('SELECT'), ('UPDATE')) AS p(name)
CROSS JOIN options o
WHERE pg_catalog.has_sequence_privilege(r.oid, p.name || o.suffix)
UNION ALL
SELECT 'routine', pg_catalog.format('%I.%I(%s)', s.nspname, r.proname,
                                   pg_catalog.pg_get_function_identity_arguments(r.oid)),
       'EXECUTE' || o.suffix
FROM pg_catalog.pg_proc r JOIN schemas s ON s.oid = r.pronamespace
CROSS JOIN options o
WHERE pg_catalog.has_function_privilege(r.oid, 'EXECUTE' || o.suffix)
UNION ALL
SELECT 'role', pg_catalog.quote_ident(r.rolname), a.name
FROM pg_catalog.pg_roles r
CROSS JOIN LATERAL (VALUES ('SUPERUSER', r.rolsuper), ('CREATEDB', r.rolcreatedb),
                           ('CREATEROLE', r.rolcreaterole), ('REPLICATION', r.rolreplication),
                           ('BYPASSRLS', r.rolbypassrls)) AS a(name, enabled)
WHERE r.rolname = current_user AND a.enabled
UNION ALL
SELECT 'role', pg_catalog.quote_ident(r.rolname), p.name
FROM pg_catalog.pg_roles r
CROSS JOIN (VALUES ('SET'), ('USAGE'), ('MEMBER WITH ADMIN OPTION')) AS p(name)
WHERE r.rolname <> current_user AND pg_catalog.pg_has_role(r.oid, p.name)
"""


def check_effective_privileges(connection: "Connection") -> None:
    actual = set(connection.execute(EFFECTIVE_PRIVILEGES).fetchall())
    unexpected = sorted(actual - EXPECTED_PRIVILEGES)
    missing = sorted(EXPECTED_PRIVILEGES - actual)
    if unexpected or missing:
        issues = [
            f"{label} {privilege} on {kind} {name}"
            for label, entries in (("unexpected", unexpected), ("missing", missing))
            for kind, name, privilege in entries
        ]
        raise DatabaseTargetError(f"Development runtime privileges differ: {'; '.join(issues)}.")


def check_runtime(connection: "Connection") -> None:
    require_database(connection, DEVELOPMENT_DB)
    require_role(connection, DEVELOPMENT_RUNTIME_ROLE)
    check_effective_privileges(connection)


@contextmanager
def audited_development_connection(password: str | None) -> Iterator["Connection"]:
    from psycopg import Error, connect

    if not password:
        raise DatabaseTargetError("Set POSTGRES_PASSWORD for the development runtime role.")
    try:
        with closing(connect(
            host=DEVELOPMENT_HOST,
            hostaddr=DEVELOPMENT_HOST,
            port=DEVELOPMENT_PORT,
            dbname=DEVELOPMENT_DB,
            user=DEVELOPMENT_RUNTIME_ROLE,
            password=password,
            connect_timeout=5,
        )) as connection:
            connection.read_only = True
            check_runtime(connection)
            yield connection
    except Error as error:
        raise DatabaseTargetError(
            f"Development PostgreSQL audit failed ({error.sqlstate or type(error).__name__}). "
            "Check the runtime credentials and development database setup."
        ) from None
