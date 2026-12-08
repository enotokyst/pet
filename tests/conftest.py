import asyncio
import os
from pathlib import Path
import uuid

from dotenv import dotenv_values
import psycopg
from psycopg import sql
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from scripts.prepare_database import connect_database, initialize_empty_database

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def pg_database():
    """A unique schema in a dedicated PostgreSQL test database, never the app database."""
    raw = os.getenv("TEST_DATABASE_URL") or dotenv_values(ROOT / ".env.test").get("TEST_DATABASE_URL", "")
    if not raw:
        pytest.fail("Set TEST_DATABASE_URL in .env.test to a dedicated *_test PostgreSQL database.")
    url = make_url(raw)
    if url.get_backend_name() != "postgresql" or not (url.database or "").endswith("_test"):
        pytest.fail("Tests require a PostgreSQL database whose name ends with _test.")
    schema = "test_" + uuid.uuid4().hex
    with connect_database(raw) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        yield raw, schema
    finally:
        with connect_database(raw) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def client(tmp_path, monkeypatch, pg_database):
    """Keep startup, users, uploads and exports out of real project data."""
    raw, schema = pg_database
    database_url = make_url(raw).set(drivername="postgresql+psycopg").render_as_string(hide_password=False)
    with connect_database(raw) as connection:
        connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        initialize_empty_database(connection)
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    monkeypatch.setenv("COOKIE_HTTPS_ONLY", "0")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin123")
    monkeypatch.setenv("SUPERADMIN_EMAIL", "owner@example.com")
    monkeypatch.setenv("SUPERADMIN_PASSWORD", "test-owner-password")
    from app import database, main, routes, web

    engine = create_async_engine(database_url, connect_args={"options": f"-csearch_path={schema}"})
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "DATABASE_URL", database_url)
    for module in (database, main):
        monkeypatch.setattr(module, "engine", engine)
        monkeypatch.setattr(module, "AsyncSessionLocal", sessions)
    for name in ("UPLOAD_DIR", "GENERATED_DIR"):
        directory = tmp_path / ("uploads" if name == "UPLOAD_DIR" else "generated")
        directory.mkdir()
        for module in (routes, web):
            monkeypatch.setattr(module, name, directory)
    with TestClient(main.app, backend_options={"loop_factory": asyncio.SelectorEventLoop}) as test_client:
        yield test_client


@pytest.fixture
def admin_client(client):
    response = client.post(
        "/login", data={"email": "admin@example.com", "password": "admin123"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].endswith("/dashboard")
    return client
