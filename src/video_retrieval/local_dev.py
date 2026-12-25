"""Commands for the isolated development PostgreSQL instance."""

import argparse
import json
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import psycopg
from psycopg import sql

from .database_safety import (
    DEVELOPMENT_DB,
    DEVELOPMENT_HOST,
    DEVELOPMENT_PORT,
    DEVELOPMENT_RUNTIME_ROLE,
    DatabaseTargetError,
    database_for_mode,
    require_database,
    require_role,
)
from .runtime_privileges import audited_development_connection, check_runtime
from .upload_settings import UploadConfigurationError, upload_max_bytes

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "video-retrieval-dev"
SERVICE = "postgres-dev"
BOOTSTRAP_USER = "video_retrieval_dev_admin"
RUNTIME_USER = DEVELOPMENT_RUNTIME_ROLE
HOST = DEVELOPMENT_HOST
PORT = DEVELOPMENT_PORT


class ComposeError(RuntimeError):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status if status > 0 else 128 - status


def compose(*args: str) -> str:
    env_file = os.environ.get("DEV_ENV_FILE", str(ROOT / ".env.dev"))
    result = subprocess.run(
        ["docker", "compose", "--project-directory", str(ROOT), "--project-name", PROJECT,
         "--env-file", env_file, "-f", str(ROOT / "compose.dev.yaml"), *args],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if result.returncode:
        message = (
            "Development Compose configuration is invalid. Check .env.dev and its required settings."
            if args[0] == "config" else
            "Development Compose command failed. Check Docker and the development service."
        )
        raise ComposeError(message, result.returncode)
    return result.stdout


def development_config() -> dict:
    config = json.loads(compose("config", "--format", "json"))
    bootstrap = config["services"][SERVICE]["environment"]["POSTGRES_PASSWORD"]
    if bootstrap == config["x-runtime-password"]:
        raise RuntimeError("Set different bootstrap and runtime passwords in .env.dev.")
    return config


def connect(database: str, user: str, password: str, *, autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(
        host=HOST, hostaddr=HOST, port=PORT, dbname=database, user=user, password=password,
        connect_timeout=5, autocommit=autocommit,
    )


def require_identity(connection: psycopg.Connection, database: str, user: str) -> None:
    require_database(connection, database)
    require_role(connection, user)


def schema_version(connection: psycopg.Connection) -> int | None:
    if not connection.execute("SELECT to_regclass('public.schema_migrations') IS NOT NULL").fetchone()[0]:
        return None
    return connection.execute("SELECT max(version) FROM public.schema_migrations").fetchone()[0]


def check_schema(connection: psycopg.Connection) -> None:
    if schema_version(connection) != 1 or connection.execute(
        """SELECT to_regclass('public.videos') IS NOT NULL AND
                  to_regclass('public.segments') IS NOT NULL AND
                  to_regclass('public.frames') IS NOT NULL AND
                  to_regclass('videos') = to_regclass('public.videos')"""
    ).fetchone()[0] is not True:
        raise RuntimeError(f"{DEVELOPMENT_DB} needs a usable schema at migration 0001. Run make init-dev.")


def provision_runtime(connection: psycopg.Connection, runtime_password: str) -> None:
    require_identity(connection, DEVELOPMENT_DB, BOOTSTRAP_USER)
    if schema_version(connection) is None:
        migration = (ROOT / "migrations/0001_mvp_schema.up.sql").read_text(encoding="utf-8")
        # psycopg runs this SQL inside the enclosing transaction.
        connection.execute(migration.replace("\\set ON_ERROR_STOP on\n", "", 1))
    check_schema(connection)

    role = sql.Identifier(RUNTIME_USER)
    verifier = connection.pgconn.encrypt_password(
        runtime_password.encode(), RUNTIME_USER.encode(), b"scram-sha-256"
    ).decode()
    connection.execute(sql.SQL(
        "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}"
    ).format(role, sql.Literal(verifier)))
    for database in ("postgres", "template0", "template1", DEVELOPMENT_DB):
        connection.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
    connection.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
        sql.Identifier(DEVELOPMENT_DB), role
    ))
    connection.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    connection.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
    connection.execute(sql.SQL("GRANT SELECT, INSERT ON public.videos TO {}").format(role))
    connection.execute(sql.SQL(
        "GRANT UPDATE (duration, resolution, fps, status) ON public.videos TO {}"
    ).format(role))
    connection.execute(sql.SQL("GRANT SELECT ON public.schema_migrations TO {}").format(role))
    # Verify the new role's effective privileges before committing its setup.
    connection.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
    check_runtime(connection)


def init_database(bootstrap_password: str, runtime_password: str) -> None:
    with closing(connect("postgres", BOOTSTRAP_USER, bootstrap_password, autocommit=True)) as maintenance:
        require_identity(maintenance, "postgres", BOOTSTRAP_USER)
        maintenance.execute("SELECT pg_advisory_lock(hashtext(%s))", (DEVELOPMENT_DB,))
        runtime_exists = maintenance.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (RUNTIME_USER,)
        ).fetchone()
        if runtime_exists is None:
            if not maintenance.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (DEVELOPMENT_DB,)
            ).fetchone():
                maintenance.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DEVELOPMENT_DB)))
            with connect(DEVELOPMENT_DB, BOOTSTRAP_USER, bootstrap_password) as connection:
                provision_runtime(connection, runtime_password)

        # Repeat setup audits the existing role without changing grants.
        with closing(connect(DEVELOPMENT_DB, RUNTIME_USER, runtime_password)) as runtime:
            runtime.read_only = True
            check_runtime(runtime)
            check_schema(runtime)
    print(f"{DEVELOPMENT_DB} is ready at migration 0001.")


def open_psql(password: str) -> None:
    container = compose("ps", "--status", "running", "-q", SERVICE).strip()
    if not container or len(container.splitlines()) != 1:
        raise RuntimeError("Development PostgreSQL is not running.")
    # Use Docker directly for the interactive stream. Compose output stays captured.
    tty = ["-t"] if sys.stdin.isatty() and sys.stdout.isatty() else []
    os.execvpe("docker", [
        "docker", "exec", "-i", *tty, "--env", "PGPASSWORD", container,
        "psql", "-X", "-h", HOST, "-U", RUNTIME_USER, "-d", DEVELOPMENT_DB,
    ], os.environ | {"PGPASSWORD": password})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("config", "postgres", "stop", "init", "db", "serve"))
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        database_for_mode("development", os.environ.get("DEV_DB"))
        database_for_mode("development", os.environ.get("POSTGRES_DB"))
        config = development_config()
        if args.action == "config":
            print("Development Compose configuration is valid.")
            return
        if args.action == "postgres":
            compose("up", "-d", "--wait", "--no-recreate", SERVICE)
            print(f"Development PostgreSQL is healthy at {HOST}:{PORT}.")
            return
        if args.action == "stop":
            compose("stop", SERVICE)
            print("Development PostgreSQL stopped.")
            return

        runtime_password = config["x-runtime-password"]
        if args.action == "init":
            bootstrap_password = config["services"][SERVICE]["environment"]["POSTGRES_PASSWORD"]
            init_database(bootstrap_password, runtime_password)
            return

        limit = upload_max_bytes(config["x-video-upload-max-bytes"]) if args.action == "serve" else None
        with audited_development_connection(runtime_password) as connection:
            check_schema(connection)

        if args.action == "db":
            open_psql(runtime_password)
            return

        env = os.environ | {
            "VIDEO_RETRIEVAL_DB_MODE": "development", "POSTGRES_DB": DEVELOPMENT_DB,
            "POSTGRES_HOST": HOST, "PGHOSTADDR": HOST, "POSTGRES_PORT": PORT,
            "POSTGRES_USER": RUNTIME_USER, "POSTGRES_PASSWORD": runtime_password,
            "VIDEO_STORAGE_DIR": "data/dev-videos", "VIDEO_UPLOAD_MAX_BYTES": str(limit),
        }
        # Child processes only need the runtime credentials.
        env.pop("DEV_POSTGRES_BOOTSTRAP_PASSWORD", None)
        env.pop("DEV_POSTGRES_RUNTIME_PASSWORD", None)
        os.execve(sys.executable, [
            sys.executable, "-m", "uvicorn", "video_retrieval.main:app", "--reload",
            "--host", HOST, "--port", str(args.port),
        ], env)
    except ComposeError as error:
        print(error, file=sys.stderr)
        raise SystemExit(error.status) from None
    except psycopg.Error as error:
        raise SystemExit(
            f"Development PostgreSQL failed during {args.action} ({error.sqlstate or type(error).__name__}). "
            "Check the development credentials and run make init-dev for first-time setup."
        ) from None
    except (RuntimeError, UploadConfigurationError) as error:
        raise SystemExit(str(error)) from None
    except (OSError, KeyError, ValueError):
        raise SystemExit("Could not read the development configuration or launch the command.") from None


if __name__ == "__main__":
    main()
