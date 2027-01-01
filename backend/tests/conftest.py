import shutil

import pytest
from fastapi.testclient import TestClient

import ai
import app
import config

from db import DATABASE_URL, connect, create_tables

# Tests empty their tables, so they only ever use this separate database.
TEST_DATABASE = "superpacs_test"
TEST_URL = DATABASE_URL.rsplit("/", 1)[0] + "/" + TEST_DATABASE


def web_client() -> TestClient:
    """The app on the test database. A crash comes back as the 500 a hospital would see."""
    return TestClient(app.create_app(TEST_URL), raise_server_exceptions=False)


@pytest.fixture(scope="session")
def test_db():
    with connect() as main:
        if not main.execute("SELECT 1 FROM pg_database WHERE datname = %s", [TEST_DATABASE]).fetchone():
            main.execute(f"CREATE DATABASE {TEST_DATABASE}")
    with connect(TEST_URL) as conn:
        create_tables(conn)
        yield conn


@pytest.fixture(autouse=True)
def safe(tmp_path_factory, monkeypatch):
    """Every test gets its own copy of the hospital files, and no test can call the real AI."""
    folder = tmp_path_factory.mktemp("config") / "hospitals"
    shutil.copytree(config.HOSPITALS, folder, ignore=shutil.ignore_patterns("approved"))
    monkeypatch.setattr(config, "HOSPITALS", folder)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    ai.ask.cache_clear()
    return folder


@pytest.fixture
def conn(test_db):
    assert test_db.info.dbname == TEST_DATABASE
    test_db.execute("TRUNCATE messages, patients, orders, reports, checked_gaps RESTART IDENTITY CASCADE")
    return test_db
