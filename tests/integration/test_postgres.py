import sqlite3
from datetime import datetime, timezone

import psycopg
from psycopg import sql
import pytest

from scripts.migrate_sqlite_to_postgres import TABLES, migrate
from scripts.prepare_database import connect_database


def legacy_database(path):
    """Small complete legacy schema; values exercise IDs, JSON, UTC and booleans."""
    with sqlite3.connect(path) as db:
        db.executescript('''
        CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT, password_hash TEXT, role TEXT, status TEXT, created_at TEXT, premium_expiry TEXT, is_active INTEGER);
        CREATE TABLE presentations(id INTEGER PRIMARY KEY, user_id INTEGER, title TEXT, status TEXT, style TEXT, created_at TEXT, updated_at TEXT, pptx_path TEXT, source_docx_path TEXT, source_docx_images_json TEXT);
        CREATE TABLE layouts(id INTEGER PRIMARY KEY, name TEXT, structure_json TEXT, owner_id INTEGER, is_public INTEGER);
        CREATE TABLE slides(id INTEGER PRIMARY KEY, presentation_id INTEGER, position INTEGER, title TEXT, text_content TEXT, image_path TEXT, layout_name TEXT, image_source_mode TEXT);
        CREATE TABLE images(id INTEGER PRIMARY KEY, user_id INTEGER, prompt TEXT, status TEXT, url TEXT, used_in_slide_id INTEGER, created_at TEXT);
        CREATE TABLE admin_logs(id INTEGER PRIMARY KEY, admin_id INTEGER, event_type TEXT, target_id INTEGER, message TEXT, timestamp TEXT);
        CREATE TABLE slide_designs(slide_id INTEGER PRIMARY KEY, document_json TEXT);
        CREATE TABLE designer_preferences(user_id INTEGER PRIMARY KEY, tag_styles_json TEXT);
        CREATE TABLE layout_uses(layout_id INTEGER, user_id INTEGER, created_at TEXT, PRIMARY KEY(layout_id,user_id));
        INSERT INTO users VALUES(17,'legacy@example.com','unchanged-hash','SUPERADMIN','CONFIRMED','2026-10-25 12:34:56.123456',NULL,1);
        INSERT INTO presentations VALUES(31,17,'Тест','READY','minimal','2026-10-25 12:34:56','2026-10-25 12:34:56','generated/keep.pptx',NULL,'[]');
        INSERT INTO layouts VALUES(9,'Подложка','{}',17,1);
        INSERT INTO slides VALUES(42,31,1,'Текст','[код]42[!код]',NULL,'custom_9','NONE');
        INSERT INTO slide_designs VALUES(42,'{"layers":[]}');
        INSERT INTO designer_preferences VALUES(17,'{"код":{"fontSize":20}}');
        INSERT INTO layout_uses VALUES(9,17,'2026-10-25 12:34:56');
        ''')
    return path


def test_migration_preserves_rows_and_sequences(tmp_path, pg_database):
    raw, schema = pg_database
    source = legacy_database(tmp_path / "legacy.db")
    before = source.read_bytes()
    with connect_database(raw) as db:
        db.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        counts = migrate(source, db)
        assert counts['users'] == counts['slides'] == counts['slide_designs'] == 1
        assert db.execute('SELECT password_hash, is_active, created_at FROM users WHERE id=17').fetchone() == (
            'unchanged-hash', True, datetime(2026,10,25,12,34,56,123456,tzinfo=timezone.utc))
        assert db.execute('SELECT pptx_path FROM presentations WHERE id=31').fetchone()[0] == 'generated/keep.pptx'
        assert db.execute('SELECT nextval(pg_get_serial_sequence(\'users\',\'id\'))').fetchone()[0] == 18
        assert db.execute('SELECT nextval(pg_get_serial_sequence(\'images\',\'id\'))').fetchone()[0] == 1
        with pytest.raises(RuntimeError, match='already contains'):
            migrate(source, db)
        assert db.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 1
    assert source.read_bytes() == before


def test_migration_rolls_back_invalid_data(tmp_path, pg_database):
    raw, schema = pg_database
    source = legacy_database(tmp_path / "invalid.db")
    with sqlite3.connect(source) as db:
        db.execute("UPDATE slides SET presentation_id=999")
    with connect_database(raw) as db:
        db.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            migrate(source, db)
        assert db.execute('SELECT tablename FROM pg_tables WHERE schemaname=current_schema()').fetchall() == []


def test_runtime_rejects_sqlite_and_missing_url(client):
    from app.database import normalize_database_url
    for value in ('', 'sqlite:///local.db', 'postgresql+asyncpg://wrong-driver/db'):
        with pytest.raises(ValueError, match='PostgreSQL'):
            normalize_database_url(value)
    assert normalize_database_url('postgres://u:p@localhost/db') == 'postgresql+psycopg://u:p@localhost/db'
