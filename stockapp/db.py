from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3

SCHEMA = (Path(__file__).resolve().parents[1] / "schema.sql").read_text(encoding="utf-8")


def connect(path):
    connection = sqlite3.connect(path, timeout=30, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.create_function("fold", 1, str.casefold, deterministic=True)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA synchronous = FULL")
    return connection


def init_db(path):
    with closing(connect(path)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(SCHEMA)


@contextmanager
def write_transaction(connection):
    # Imports hold the write lock while comparing natural keys and inserting rows.
    # A nested operation can roll back its own changes before the import handles the error.
    if connection.in_transaction:
        connection.execute("SAVEPOINT stock_write")
        try:
            yield
        except BaseException:
            connection.execute("ROLLBACK TO stock_write")
            raise
        finally:
            connection.execute("RELEASE stock_write")
        return

    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise


@contextmanager
def read_snapshot(connection):
    connection.execute("SAVEPOINT stock_snapshot")
    try:
        yield
    finally:
        connection.execute("RELEASE stock_snapshot")
