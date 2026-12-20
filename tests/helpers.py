from __future__ import annotations

import io
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

from stockapp import db, inventory


class DatabaseTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="stockapp-test-")
        self.addCleanup(directory.cleanup)
        self.db_path = os.path.join(directory.name, "stock.db")
        db.init_db(self.db_path)
        self.conn = db.connect(self.db_path)
        self.addCleanup(self.conn.close)

    def count(self, table: str) -> int:
        return self.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def balance(self, warehouse_id: int, product_id: int) -> int:
        return inventory.get_balance(self.conn, warehouse_id, product_id)

    def balance_record_exists(self, warehouse_id: int, product_id: int) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM stock_balances WHERE warehouse_id = ? AND product_id = ?",
            (warehouse_id, product_id),
        ).fetchone()
        return row is not None

    def run_concurrently(self, count: int, action):
        barrier = threading.Barrier(count)
        results = [None] * count

        def worker(index):
            conn = db.connect(self.db_path)
            try:
                barrier.wait()
                results[index] = action(conn, index)
            except Exception as error:
                results[index] = error
            finally:
                conn.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        return results


class WebClient:
    def __init__(self, app):
        self.app = app

    def request(self, method, path, form=None, headers=None):
        environ = {}
        setup_testing_defaults(environ)
        path, _, query = path.partition("?")
        body = urlencode(form, doseq=True).encode() if form is not None else b""
        environ.update(
            REQUEST_METHOD=method,
            PATH_INFO=path,
            QUERY_STRING=query,
            CONTENT_TYPE="application/x-www-form-urlencoded",
            CONTENT_LENGTH=str(len(body)),
        )
        environ["wsgi.input"] = io.BytesIO(body)
        environ["wsgi.errors"] = io.StringIO()
        for name, value in (headers or {}).items():
            environ["HTTP_" + name.upper().replace("-", "_")] = value
        captured = {}

        def start_response(status, response_headers, exc_info=None):
            captured["status"] = int(status.split()[0])
            captured["headers"] = dict(response_headers)

        chunks = self.app(environ, start_response)
        return SimpleNamespace(body=b"".join(chunks).decode("utf-8"), **captured)

    def get(self, path, **kwargs):
        return self.request("GET", path, **kwargs)

    def post(self, path, form, **kwargs):
        return self.request("POST", path, form=form, **kwargs)
