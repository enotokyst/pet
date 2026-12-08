"""Initialize an EMPTY PostgreSQL database selected by DATABASE_URL; no role/password changes."""
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = ROOT / "scripts" / "schema_postgres.sql"


def connect_database(url):
    """Use libpq's PostgreSQL URI without SQLAlchemy's driver suffix."""
    url = url.strip().replace("postgresql+psycopg://", "postgresql://", 1)
    if not url.startswith(("postgresql://", "postgres://")):
        raise ValueError("Set DATABASE_URL to a PostgreSQL connection URI.")
    return psycopg.connect(url, connect_timeout=5)


def initialize_empty_database(connection):
    """Fail on an existing schema rather than silently change existing data or constraints."""
    tables = connection.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
    ).fetchall()
    if tables:
        raise RuntimeError("Target schema already contains tables; initialization refused.")
    connection.execute(SCHEMA.read_text(encoding="utf-8-sig"))


def main():
    load_dotenv(ROOT / ".env")
    with connect_database(os.getenv("DATABASE_URL", "")) as connection:
        initialize_empty_database(connection)
    print("PostgreSQL schema created. Start PresentAI using PyCharm Run.")


if __name__ == "__main__":
    main()
