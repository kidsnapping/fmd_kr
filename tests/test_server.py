from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from urllib.parse import urlencode

from stockapp import db, inventory

from .test_web import cells

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


class Server:
    def __init__(self, db_path):
        self.process = subprocess.Popen(
            [sys.executable, "-m", "stockapp", "--db", db_path, "--port", "0"],
            cwd=PROJECT_ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )
        line = self.process.stdout.readline()
        match = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
        if match is None:
            self.stop()
            raise RuntimeError(f"server did not start: {line!r}")
        self.base = f"http://127.0.0.1:{match.group(1)}"

    def request(self, path, form=None):
        data = urlencode(form, doseq=True).encode() if form is not None else None
        try:
            with _opener.open(self.base + path, data=data, timeout=30) as response:
                return response.status, response.headers, response.read().decode()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read().decode()

    def stop(self):
        self.process.terminate()
        self.process.wait(timeout=10)
        self.process.stdout.close()


class ServerProcessTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="stockapp-server-")
        self.addCleanup(directory.cleanup)
        self.db_path = os.path.join(directory.name, "stock.db")

    def start(self):
        server = Server(self.db_path)
        self.addCleanup(lambda: server.process.poll() is not None or server.stop())
        return server

    def ids(self):
        conn = db.connect(self.db_path)
        try:
            products = {p["sku"]: p["id"] for p in inventory.list_products(conn)}
            warehouses = {w["code"]: w["id"] for w in inventory.list_warehouses(conn)}
            return products, warehouses
        finally:
            conn.close()

    @staticmethod
    def movement(movement_type, product, quantity, source="", destination=""):
        return {"type": movement_type, "source_warehouse_id": str(source),
                "destination_warehouse_id": str(destination), "product_id": [str(product)],
                "quantity": [quantity], "note": "", "action": "post"}

    def test_concurrent_posts_and_restart(self):
        server = self.start()
        for code in ("A", "B"):
            status, _, _ = server.request("/warehouses/new", {"code": code, "name": f"Warehouse {code}"})
            self.assertEqual(status, 303)
        for sku, name in (("WID-1", "Widget"), ("GAD-1", "Gadget")):
            status, _, _ = server.request("/products/new", {"sku": sku, "name": name,
                                                            "unit_of_measure": "pcs"})
            self.assertEqual(status, 303)
        products, warehouses = self.ids()
        widget, gadget, a, b = products["WID-1"], products["GAD-1"], warehouses["A"], warehouses["B"]


        for form in (self.movement("receipt", widget, "10", destination=a),
                     self.movement("transfer", widget, "4", source=a, destination=b),
                     self.movement("issue", widget, "3", source=b),
                     self.movement("receipt", gadget, "10", destination=a)):
            status, headers, body = server.request("/movements/new", form)
            self.assertEqual(status, 303, body)
            self.assertRegex(headers["Location"], r"^/movements/new\?posted=\d+$")


        barrier = threading.Barrier(2)
        statuses = []

        def issue():
            barrier.wait()
            statuses.append(server.request("/movements/new",
                                           self.movement("issue", gadget, "6", source=a))[0])

        threads = [threading.Thread(target=issue) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        self.assertEqual(sorted(statuses), [303, 422])


        server.stop()
        server = self.start()

        status, _, body = server.request("/products")
        self.assertEqual(status, 200)
        self.assertEqual([row[0] for row in cells(body)], ["GAD-1", "WID-1"])
        _, _, body = server.request("/warehouses")
        self.assertEqual([row[0] for row in cells(body)], ["A", "B"])
        _, _, body = server.request("/movements")
        self.assertEqual([row[2] for row in cells(body)],
                         ["Расход", "Приход", "Расход", "Перемещение", "Приход"])
        _, _, body = server.request("/balances")
        self.assertEqual([(row[0], row[2], row[3]) for row in cells(body)],
                         [("GAD-1", "A — Warehouse A", "4"),
                          ("WID-1", "A — Warehouse A", "6"),
                          ("WID-1", "B — Warehouse B", "1")])


if __name__ == "__main__":
    unittest.main()
