"""One-time lossless SQLite -> empty PostgreSQL migration; the source is read-only."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3

from dotenv import load_dotenv
from psycopg import sql

try:
    from .prepare_database import ROOT, connect_database, initialize_empty_database
except ImportError:
    from prepare_database import ROOT, connect_database, initialize_empty_database

TABLES = ("users", "presentations", "layouts", "slides", "images", "admin_logs",
          "slide_designs", "designer_preferences", "layout_uses")
BOOLS = {("users", "is_active"), ("layouts", "is_public")}
DATES = {"created_at", "updated_at", "premium_expiry", "timestamp"}


def convert_value(table, column, value):
    if value is None:
        return None
    if (table, column) in BOOLS:
        if value not in (0, 1):
            raise ValueError(f"Invalid boolean in {table}.{column}")
        return bool(value)
    if column in DATES:
        moment = datetime.fromisoformat(value)
        # Legacy SQLAlchemy/SQLite lost tzinfo; this application always wrote UTC.
        return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment
    return value


def migrate(source, connection):
    """Copy all values in one transaction; reject populated targets and check every row."""
    source = Path(source).resolve(strict=True)
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as old:
        old.execute("BEGIN")  # Stable read snapshot, never open/create a writable source.
        if old.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Source has broken foreign keys; migration refused.")
        actual = {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if actual != set(TABLES):
            raise ValueError("Source tables do not match this version of PresentAI.")
        counts = {}
        with connection.transaction():
            initialize_empty_database(connection)
            for table in TABLES:
                cursor = old.execute(f'SELECT * FROM "{table}"')
                columns = [item[0] for item in cursor.description]
                rows = [tuple(convert_value(table, c, v) for c, v in zip(columns, row)) for row in cursor]
                fields = sql.SQL(", ").join(map(sql.Identifier, columns))
                if rows:
                    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                        sql.Identifier(table), fields,
                        sql.SQL(", ").join(sql.Placeholder() for _ in columns))
                    with connection.cursor() as target:
                        target.executemany(query, rows)
                copied = connection.execute(sql.SQL("SELECT {} FROM {}").format(fields, sql.Identifier(table))).fetchall()
                if Counter(rows) != Counter(copied):
                    raise RuntimeError(f"Row verification failed for {table}")
                counts[table] = len(rows)
                if "id" in columns:
                    sequence = connection.execute("SELECT pg_get_serial_sequence(%s, 'id')", (table,)).fetchone()[0]
                    maximum = max((row[columns.index("id")] for row in rows), default=0)
                    connection.execute("SELECT setval(%s::regclass, %s, %s)", (sequence, max(1, maximum), bool(rows)))
        return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    with connect_database(os.getenv("DATABASE_URL", "")) as connection:
        counts = migrate(args.source, connection)
    print(json.dumps(counts, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
