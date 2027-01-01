import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://superpacs:superpacs@localhost:5440/superpacs")
SCHEMA = (Path(__file__).parent / "schema.sql").read_text()


def connect(url: str = DATABASE_URL) -> psycopg.Connection:
    """Each statement saves on its own, unless it is inside `with conn.transaction()`."""
    return psycopg.connect(url, autocommit=True, row_factory=dict_row)


def create_tables(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
