import json
import sqlite3
from pathlib import Path

from analytics import analytics
from import_data import export, load
from main import ROOT, QUERIES, VALUES, operations
from stockapp import inventory, web
from .helpers import DatabaseTestCase, WebClient


class CourseTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.folder = ROOT / "data" / "small"
        self.log = load(self.conn, self.folder)

    def snapshot(self):
        return list(self.conn.iterdump())

    def test_import_twice(self):
        before = self.snapshot()
        self.assertEqual(self.log, load(self.conn, self.folder))
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.log["total"], 17)
        self.assertEqual(self.log["errors"], [
            dict(source="stock.json/documents", position=4, reason="неизвестная ссылка X99")])

    def test_import_conflict(self):
        inventory.update_product(self.conn, 1, "B01", "Изменённый болт", "шт.")
        before = self.snapshot()
        self.assertIn("конфликт артикула", load(self.conn, self.folder)["errors"][0]["reason"])
        self.assertEqual(before, self.snapshot())

    def test_sql_constraints(self):
        for sql in ("INSERT INTO products VALUES (9,'B01','Повтор','шт.')",
                    "INSERT INTO movement_lines VALUES (1,999,1)",
                    "INSERT INTO movement_lines VALUES (1,3,0)"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute(sql)

    def test_empty_and_null(self):
        self.assertEqual(list(self.conn.execute(QUERIES[0], dict(VALUES, start="2027-01-01",
                                                                stop="2027-02-01"))), [])
        self.assertEqual([tuple(r) for r in self.conn.execute(QUERIES[2])],
                         [(1, None, "A"), (2, "A", "B"), (3, "B", None)])

    def test_operations(self):
        before = self.snapshot()
        result = operations(self.conn)
        self.assertEqual(len(result), 12)
        self.assertEqual(result["1"], [dict(id=2, posted_at="2026-03-02T08:00:00.000000Z")])
        self.assertEqual(result["5"], [dict(sku="B01", balance=1000), dict(sku="G01", balance=2000),
                                       dict(sku="S01", balance=0)])
        self.assertEqual(result["8"][0], dict(code="B", short_items=3, shortage_milli=6000))
        self.assertEqual(result["9"], [dict(sku="S01")])
        self.assertEqual((result["11"], result["12"]), (1, 1))
        self.assertEqual(before, self.snapshot())

    def test_rollback_after_debit(self):
        self.conn.execute("""
            CREATE TEMP TRIGGER fail_credit BEFORE UPDATE ON stock_balances
            WHEN NEW.warehouse_id=2
            BEGIN SELECT RAISE(ABORT, 'сбой зачисления'); END""")
        before = self.snapshot()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "сбой зачисления"):
            inventory.post_movement(self.conn, "transfer", [(1, "1")], 1, 2)
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(before, self.snapshot())

    def test_json_round_trip(self):
        path = Path(self.db_path).with_suffix(".json")
        result = export(self.conn, path)
        self.assertEqual(result, json.loads(path.read_text(encoding="utf-8")))
        self.assertIsNone(result["movements"][0]["source_warehouse_id"])
        self.assertIsNone(result["movements"][1]["note"])
        self.assertEqual(result["movement_lines"][0], dict(movement_id=1, product_id=1, quantity_milli=10000))

    def test_star(self):
        report = analytics(self.conn)
        self.assertEqual(report["totals"], [dict(unit="шт.", facts=5, transferred=6000, issued=3000)])
        self.assertEqual([r["percent"] for r in report["shares"]], [100, 0])
        self.assertEqual([r["transfers"] for r in report["frequency"]], [1, 1])
        self.assertEqual([r["transferred"] for r in report["daily"]], [0, 6000, 0])

    def test_no_outflow(self):
        store = inventory.create_warehouse(self.conn, "D", "Запад")
        inventory.post_movement(self.conn, "receipt", [(1, "2")], destination_warehouse_id=store)
        self.assertIsNone(analytics(self.conn)["shares"][-1]["percent"])

    def test_russian_input(self):
        client = WebClient(web.App(self.db_path))
        self.assertEqual([r["sku"] for r in inventory.list_products(self.conn, "болт")], ["B01"])
        result = client.post("/movements/new", dict(type="receipt", destination_warehouse_id=2,
                                                    product_id=1, quantity="1,125"))
        self.assertEqual(result.status, 303)
        body = client.get("/balances").body
        for label in ('lang="ru"', "2,125", "Болт М8", "Остатки", "Новый документ"):
            self.assertIn(label, body)
