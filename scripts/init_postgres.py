"""Create and initialize the PostgreSQL database used by PresentAI.

Typical Windows usage (PostgreSQL/pgAdmin installed locally):

    python scripts/init_postgres.py

Configuration is read from .env. See .env.postgres.example.
The script can:
  * create the application PostgreSQL role;
  * create the database owned by that role;
  * apply scripts/schema_postgres.sql;
  * create/update the initial ADMIN account;
  * print the DATABASE_URL that should be placed in .env.

Use --reset only when you intentionally want to DROP and recreate the app database.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import quote

import psycopg
from psycopg import sql
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from app.security import generate_password_hash  # noqa: E402
SCHEMA_FILE = Path(__file__).resolve().with_name("schema_postgres.sql")
ENV_FILE = PROJECT_ROOT / ".env"


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create PostgreSQL database for PresentAI")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="DROP the target database if it exists, then recreate it. DATA WILL BE LOST.",
    )
    parser.add_argument(
        "--skip-admin",
        action="store_true",
        help="Do not create/update the initial application ADMIN account.",
    )
    return parser.parse_args()


def admin_connection_kwargs() -> dict:
    return {
        "host": env("PG_ADMIN_HOST", "127.0.0.1"),
        "port": int(env("PG_ADMIN_PORT", "5432")),
        "dbname": env("PG_ADMIN_DATABASE", "postgres"),
        "user": env("PG_ADMIN_USER", "postgres"),
        "password": env("PG_ADMIN_PASSWORD", ""),
        "connect_timeout": 10,
    }


def app_db_settings() -> tuple[str, str, str]:
    db_name = env("APP_DB_NAME", "presentai")
    db_user = env("APP_DB_USER", "presentai_user")
    db_password = env("APP_DB_PASSWORD", "presentai_change_me")
    return db_name, db_user, db_password


def ensure_role(conn: psycopg.Connection, role_name: str, role_password: str) -> None:
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role_name,)).fetchone()
    if not exists:
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(role_name), sql.Literal(role_password)
            )
        )
        print(f"[OK] PostgreSQL role created: {role_name}")
    else:
        # Keep the script deterministic: credentials from .env become current credentials.
        conn.execute(
            sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(
                sql.Identifier(role_name), sql.Literal(role_password)
            )
        )
        print(f"[OK] PostgreSQL role exists; password synchronized: {role_name}")


def terminate_database_connections(conn: psycopg.Connection, db_name: str) -> None:
    conn.execute(
        """
        SELECT pg_terminate_backend(pid)
        FROM pg_stat_activity
        WHERE datname = %s
          AND pid <> pg_backend_pid()
        """,
        (db_name,),
    )


def ensure_database(
    conn: psycopg.Connection,
    db_name: str,
    owner_name: str,
    reset: bool = False,
) -> None:
    exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)).fetchone()

    if exists and reset:
        print(f"[WARN] Reset requested. Dropping database: {db_name}")
        terminate_database_connections(conn, db_name)
        conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(db_name)))
        exists = None

    if not exists:
        conn.execute(
            sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8'").format(
                sql.Identifier(db_name), sql.Identifier(owner_name)
            )
        )
        print(f"[OK] Database created: {db_name}")
    else:
        conn.execute(
            sql.SQL("ALTER DATABASE {} OWNER TO {}").format(
                sql.Identifier(db_name), sql.Identifier(owner_name)
            )
        )
        print(f"[OK] Database already exists: {db_name}")


def app_connection_kwargs(db_name: str, db_user: str, db_password: str) -> dict:
    admin = admin_connection_kwargs()
    return {
        "host": admin["host"],
        "port": admin["port"],
        "dbname": db_name,
        "user": db_user,
        "password": db_password,
        "connect_timeout": 10,
    }


def apply_schema(conn: psycopg.Connection) -> None:
    if not SCHEMA_FILE.exists():
        raise FileNotFoundError(f"Schema file not found: {SCHEMA_FILE}")
    schema_sql = SCHEMA_FILE.read_text(encoding="utf-8")
    statements = [statement.strip() for statement in schema_sql.split(";") if statement.strip()]
    for statement in statements:
        conn.execute(statement)
    conn.commit()
    print(f"[OK] Schema applied from: {SCHEMA_FILE.name} ({len(statements)} statements)")


def ensure_admin_account(conn: psycopg.Connection) -> None:
    email = env("ADMIN_EMAIL", "admin@example.com").lower()
    password = env("ADMIN_PASSWORD", "admin123")
    password_hash = generate_password_hash(password)

    conn.execute(
        """
        INSERT INTO users (email, password_hash, role, status, is_active)
        VALUES (%s, %s, 'ADMIN', 'CONFIRMED', TRUE)
        ON CONFLICT (email) DO UPDATE SET
            password_hash = EXCLUDED.password_hash,
            role = 'ADMIN',
            status = 'CONFIRMED',
            is_active = TRUE
        """,
        (email, password_hash),
    )
    conn.commit()
    print(f"[OK] Application ADMIN account is ready: {email}")


def database_url(db_name: str, db_user: str, db_password: str) -> str:
    host = env("PG_ADMIN_HOST", "127.0.0.1")
    port = env("PG_ADMIN_PORT", "5432")
    return (
        "postgresql+psycopg://"
        f"{quote(db_user, safe='')}:{quote(db_password, safe='')}@"
        f"{host}:{port}/{quote(db_name, safe='')}"
    )


def main() -> int:
    load_dotenv(ENV_FILE if ENV_FILE.exists() else None)
    args = parse_args()
    db_name, db_user, db_password = app_db_settings()

    print("PresentAI PostgreSQL initializer")
    print("--------------------------------")
    print(f"Server: {env('PG_ADMIN_HOST', '127.0.0.1')}:{env('PG_ADMIN_PORT', '5432')}")
    print(f"Database: {db_name}")
    print(f"Application role: {db_user}")

    try:
        # CREATE DATABASE cannot run inside a transaction block, so autocommit is required.
        with psycopg.connect(**admin_connection_kwargs(), autocommit=True) as admin_conn:
            ensure_role(admin_conn, db_user, db_password)
            ensure_database(admin_conn, db_name, db_user, reset=args.reset)

        with psycopg.connect(**app_connection_kwargs(db_name, db_user, db_password)) as app_conn:
            apply_schema(app_conn)
            if not args.skip_admin:
                ensure_admin_account(app_conn)

    except psycopg.OperationalError as exc:
        print("\n[ERROR] Cannot connect to PostgreSQL.", file=sys.stderr)
        print("Check that PostgreSQL is running and verify PG_ADMIN_* values in .env.", file=sys.stderr)
        print(f"Details: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"\n[ERROR] Initialization failed: {exc}", file=sys.stderr)
        return 1

    url = database_url(db_name, db_user, db_password)
    print("\n[SUCCESS] PostgreSQL is ready for PresentAI.")
    print("Add or replace this line in .env:")
    print(f"DATABASE_URL={url}")
    print("\nIn pgAdmin 4, refresh Databases: the new database should appear there.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
