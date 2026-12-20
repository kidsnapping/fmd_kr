from __future__ import annotations

import sqlite3
import unittest
from datetime import date, timedelta
from decimal import Decimal

from stockapp import inventory
from stockapp.inventory import (
    ISSUE, MAX_QUANTITY_MILLI, RECEIPT, TRANSFER, format_quantity, parse_quantity,
)

from .helpers import DatabaseTestCase


class QuantityTests(unittest.TestCase):
    def test_parses_up_to_three_decimal_places_exactly(self):
        cases = {
            "10": 10000, "1.5": 1500, "0.001": 1, ".5": 500, "5.": 5000,
            "1.5000": 1500, "+2": 2000, " 3.25 ": 3250, Decimal("1.234"): 1234,
            7: 7000, "999999999999.999": MAX_QUANTITY_MILLI,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_quantity(text), expected)

    def test_rejects_invalid_quantities(self):
        cases = {
            "": "укажите",
            None: "укажите",
            "0": "больше нуля",
            "0.000": "больше нуля",
            "-1": "больше нуля",
            "1.0001": "не более трёх знаков после запятой",
            "0.0005": "не более трёх знаков после запятой",
            "abc": "некорректное число",
            "1e3": "некорректное число",
            "1,5": "некорректное число",
            ".": "некорректное число",
            "NaN": "некорректное число",
            "١": "некорректное число",
            "1000000000000": "не должно превышать",
        }
        for text, reason in cases.items():
            with self.subTest(text=text):
                with self.assertRaises(ValueError) as caught:
                    parse_quantity(text)
                self.assertIn(reason, str(caught.exception))

    def test_formats_without_trailing_zeros(self):
        self.assertEqual(format_quantity(0), "0")
        self.assertEqual(format_quantity(6000), "6")
        self.assertEqual(format_quantity(1500), "1.5")
        self.assertEqual(format_quantity(1), "0.001")
        self.assertEqual(format_quantity(1230), "1.23")


class CatalogTests(DatabaseTestCase):
    def test_create_edit_and_search_products(self):
        widget = inventory.create_product(self.conn, " WID-1 ", " Widget ", "pcs")
        inventory.create_product(self.conn, "BOLT-10", "Hex bolt 10mm", "pcs")
        inventory.update_product(self.conn, widget, "WID-1", "Blue widget", "box")

        product = inventory.get_product(self.conn, widget)
        self.assertEqual((product["sku"], product["name"], product["unit_of_measure"]),
                         ("WID-1", "Blue widget", "box"))
        self.assertEqual([p["sku"] for p in inventory.list_products(self.conn, "wid")], ["WID-1"])
        self.assertEqual([p["sku"] for p in inventory.list_products(self.conn, "hex")], ["BOLT-10"])
        self.assertEqual([p["sku"] for p in inventory.list_products(self.conn, "%")], [])
        self.assertEqual(len(inventory.list_products(self.conn)), 2)

    def test_sku_and_code_are_unique(self):
        first = inventory.create_product(self.conn, "WID-1", "Widget", "pcs")
        second = inventory.create_product(self.conn, "WID-2", "Widget 2", "pcs")
        with self.assertRaises(inventory.ValidationError) as caught:
            inventory.create_product(self.conn, "WID-1", "Other", "pcs")
        self.assertIn('Артикул "WID-1" уже используется', str(caught.exception))
        with self.assertRaises(inventory.ValidationError):
            inventory.update_product(self.conn, second, "WID-1", "Widget 2", "pcs")
        inventory.update_product(self.conn, first, "WID-1", "Renamed", "pcs")

        inventory.create_warehouse(self.conn, "A", "Warehouse A")
        with self.assertRaises(inventory.ValidationError):
            inventory.create_warehouse(self.conn, "A", "Another A")
        self.assertEqual(self.count("products"), 2)
        self.assertEqual(self.count("warehouses"), 1)

    def test_required_fields(self):
        with self.assertRaises(inventory.ValidationError) as caught:
            inventory.create_product(self.conn, " ", "", None)
        self.assertEqual([p.field for p in caught.exception.problems],
                         ["sku", "name", "unit_of_measure"])
        with self.assertRaises(inventory.ValidationError):
            inventory.create_warehouse(self.conn, "A", "  ")

    def test_editing_missing_record(self):
        with self.assertRaises(inventory.NotFoundError):
            inventory.update_product(self.conn, 999, "X", "X", "pcs")
        with self.assertRaises(inventory.NotFoundError):
            inventory.update_warehouse(self.conn, 999, "X", "X")


class MovementRuleTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.a = inventory.create_warehouse(self.conn, "A", "Warehouse A")
        self.b = inventory.create_warehouse(self.conn, "B", "Warehouse B")
        self.widget = inventory.create_product(self.conn, "WID-1", "Widget", "pcs")
        self.gadget = inventory.create_product(self.conn, "GAD-1", "Gadget", "kg")
        inventory.post_movement(self.conn, RECEIPT, [(self.widget, "10"), (self.gadget, "5")],
                                destination_warehouse_id=self.a)
        self.movements = self.count("movements")

    def assert_rejected(self, *args, **kwargs):
        with self.assertRaises(inventory.ValidationError) as caught:
            inventory.post_movement(self.conn, *args, **kwargs)
        self.assertEqual(self.count("movements"), self.movements, "a movement was saved")
        self.assertEqual(self.balance(self.a, self.widget), 10000)
        self.assertEqual(self.balance(self.a, self.gadget), 5000)
        return caught.exception.problems

    def test_receipt_adds_to_destination_and_creates_balance_record(self):
        self.assertFalse(self.balance_record_exists(self.b, self.widget))
        self.assertEqual(self.balance(self.b, self.widget), 0)
        inventory.post_movement(self.conn, RECEIPT, [(self.widget, "2.5")],
                                destination_warehouse_id=self.b, note="  first delivery ")
        self.assertEqual(self.balance(self.b, self.widget), 2500)
        movement = inventory.list_movements(self.conn)[0]
        self.assertEqual(movement["note"], "first delivery")
        self.assertIsNone(movement["source_warehouse_id"])

    def test_issue_and_transfer_effects(self):
        inventory.post_movement(self.conn, ISSUE, [(self.widget, "0.25")], source_warehouse_id=self.a)
        self.assertEqual(self.balance(self.a, self.widget), 9750)
        inventory.post_movement(self.conn, TRANSFER, [(self.widget, "9.75"), (self.gadget, "5")],
                                source_warehouse_id=self.a, destination_warehouse_id=self.b)
        self.assertEqual(self.balance(self.a, self.widget), 0)
        self.assertEqual(self.balance(self.b, self.widget), 9750)
        self.assertEqual(self.balance(self.a, self.gadget), 0)
        self.assertEqual(self.balance(self.b, self.gadget), 5000)
        self.assertIsNone(inventory.list_movements(self.conn)[0]["note"])

    def test_fixed_point_has_no_rounding_drift(self):
        for _ in range(10):
            inventory.post_movement(self.conn, RECEIPT, [(self.widget, "0.1")],
                                    destination_warehouse_id=self.b)
        self.assertEqual(self.balance(self.b, self.widget), 1000)
        inventory.post_movement(self.conn, ISSUE, [(self.widget, "1")], source_warehouse_id=self.b)
        self.assertEqual(self.balance(self.b, self.widget), 0)

    def test_warehouse_fields_must_match_type(self):
        cases = [
            (RECEIPT, {}, "Укажите склад-получатель"),
            (RECEIPT, {"source_warehouse_id": self.a, "destination_warehouse_id": self.b},
             "При операции «Приход» поле «Склад-отправитель» не заполняется"),
            (ISSUE, {}, "Укажите склад-отправитель"),
            (ISSUE, {"source_warehouse_id": self.a, "destination_warehouse_id": self.b},
             "При операции «Расход» поле «Склад-получатель» не заполняется"),
            (TRANSFER, {"source_warehouse_id": self.a}, "Укажите склад-получатель"),
            (TRANSFER, {"destination_warehouse_id": self.b}, "Укажите склад-отправитель"),
            (TRANSFER, {"source_warehouse_id": self.a, "destination_warehouse_id": self.a},
             "должны различаться"),
            (ISSUE, {"source_warehouse_id": 999}, "Склад-отправитель (ID 999) не найден"),
            (ISSUE, {"source_warehouse_id": "x"}, "Неверная ссылка на склад"),
        ]
        for movement_type, warehouses, reason in cases:
            with self.subTest(type=movement_type, warehouses=warehouses):
                problems = self.assert_rejected(movement_type, [(self.widget, "1")], **warehouses)
                self.assertIn(reason, " / ".join(map(str, problems)))

    def test_type_is_required_and_known(self):
        for movement_type, reason in (("", "Укажите"), ("adjust", "Недопустимый"),
                                      ("Приход", "Недопустимый")):
            with self.subTest(type=movement_type):
                problems = self.assert_rejected(movement_type, [(self.widget, "1")],
                                                destination_warehouse_id=self.a)
                self.assertIn(reason, str(problems[0]))

    def test_at_least_one_line(self):
        problems = self.assert_rejected(RECEIPT, [], destination_warehouse_id=self.a)
        self.assertIn("хотя бы одну позицию", str(problems[0]))

    def test_each_product_once_per_movement(self):
        problems = self.assert_rejected(
            RECEIPT, [(self.widget, "1"), (self.gadget, "1"), (self.widget, "2")],
            destination_warehouse_id=self.a)
        (problem,) = problems
        self.assertEqual((problem.line, problem.product), (3, "WID-1 (Widget)"))
        self.assertIn("только один раз", problem.message)

    def test_product_references_and_quantities_are_validated(self):
        problems = self.assert_rejected(
            RECEIPT,
            [(999, "1"), ("", "1"), (self.widget, "0"), (self.gadget, "1.2345"), ("abc", "1")],
            destination_warehouse_id=self.a)
        self.assertEqual([str(p) for p in problems], [
            "Строка 1, товар ID 999: товар не найден",
            "Строка 2: выберите товар",
            "Строка 3, товар WID-1 (Widget): количество должно быть больше нуля",
            "Строка 4, товар GAD-1 (Gadget): допустимо не более трёх знаков после запятой",
            'Строка 5, товар "abc": неверная ссылка на товар',
        ])

    def test_every_failing_line_is_reported_with_its_product(self):
        problems = self.assert_rejected(
            TRANSFER, [(self.widget, "11"), (self.gadget, "6")],
            source_warehouse_id=self.a, destination_warehouse_id=self.b)
        self.assertEqual([str(p) for p in problems], [
            "Строка 1, товар WID-1 (Widget): недостаточно товара на складе A: "
            "доступно 10 pcs, запрошено 11 pcs",
            "Строка 2, товар GAD-1 (Gadget): недостаточно товара на складе A: "
            "доступно 5 kg, запрошено 6 kg",
        ])
        self.assertFalse(self.balance_record_exists(self.b, self.widget))

    def test_issue_from_warehouse_without_balance_record(self):
        problems = self.assert_rejected(ISSUE, [(self.widget, "1")], source_warehouse_id=self.b)
        self.assertIn("доступно 0 pcs, запрошено 1 pcs", str(problems[0]))

    def test_balance_cannot_exceed_fixed_point_range(self):
        inventory.post_movement(self.conn, RECEIPT, [(self.widget, "999999999999.999")],
                                destination_warehouse_id=self.b)
        self.movements = self.count("movements")
        problems = self.assert_rejected(RECEIPT, [(self.widget, "0.001")],
                                        destination_warehouse_id=self.b)
        self.assertIn("превысит", str(problems[0]))
        self.assertEqual(self.balance(self.b, self.widget), MAX_QUANTITY_MILLI)

    def test_posted_movements_are_read_only(self):
        movement_id = inventory.list_movements(self.conn)[0]["id"]
        statements = [
            ("UPDATE movements SET note = 'x' WHERE id = ?", (movement_id,)),
            ("DELETE FROM movements WHERE id = ?", (movement_id,)),
            ("UPDATE movement_lines SET quantity_milli = 1 WHERE movement_id = ?", (movement_id,)),
            ("DELETE FROM movement_lines WHERE movement_id = ?", (movement_id,)),
        ]
        for sql, params in statements:
            with self.subTest(sql=sql):
                with self.assertRaisesRegex(sqlite3.DatabaseError, "только для чтения"):
                    self.conn.execute(sql, params)
        header, lines = inventory.get_movement(self.conn, movement_id)
        self.assertIsNone(header["note"])
        self.assertEqual(len(lines), 2)

    def test_database_rejects_negative_balances_and_bad_movements(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("UPDATE stock_balances SET quantity_milli = -1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO movements (type, posted_at, source_warehouse_id)"
                " VALUES ('receipt', '2026-01-01T00:00:00.000000Z', ?)", (self.a,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO movements (type, posted_at, source_warehouse_id,"
                " destination_warehouse_id) VALUES ('transfer', '2026-01-01T00:00:00.000000Z', ?, ?)",
                (self.a, self.a))


class HistoryTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.a = inventory.create_warehouse(self.conn, "A", "Warehouse A")
        self.b = inventory.create_warehouse(self.conn, "B", "Warehouse B")
        self.c = inventory.create_warehouse(self.conn, "C", "Warehouse C")
        self.widget = inventory.create_product(self.conn, "WID-1", "Widget", "pcs")
        self.gadget = inventory.create_product(self.conn, "GAD-1", "Gadget", "kg")
        post = inventory.post_movement
        self.receipt = post(self.conn, RECEIPT, [(self.widget, "10")], destination_warehouse_id=self.a)
        self.receipt_gadget = post(self.conn, RECEIPT, [(self.gadget, "3")], destination_warehouse_id=self.c)
        self.transfer = post(self.conn, TRANSFER, [(self.widget, "4")],
                             source_warehouse_id=self.a, destination_warehouse_id=self.b)
        self.issue = post(self.conn, ISSUE, [(self.widget, "3")], source_warehouse_id=self.b)

    def ids(self, **filters):
        return [m["id"] for m in inventory.list_movements(self.conn, **filters)]

    def test_newest_first(self):
        self.assertEqual(self.ids(), [self.issue, self.transfer, self.receipt_gadget, self.receipt])

    def test_filters(self):
        self.assertEqual(self.ids(movement_type=TRANSFER), [self.transfer])
        self.assertEqual(self.ids(product_id=self.gadget), [self.receipt_gadget])

        self.assertEqual(self.ids(warehouse_id=self.b), [self.issue, self.transfer])
        self.assertEqual(self.ids(warehouse_id=self.a), [self.transfer, self.receipt])
        self.assertEqual(self.ids(warehouse_id=self.a, movement_type=RECEIPT), [self.receipt])

    def test_date_range_is_inclusive(self):
        today = date.fromisoformat(inventory.list_movements(self.conn)[0]["posted_at"][:10])
        yesterday, tomorrow = today - timedelta(days=1), today + timedelta(days=1)
        self.assertEqual(len(self.ids(date_from=today, date_to=today)), 4)
        self.assertEqual(len(self.ids(date_from=today)), 4)
        self.assertEqual(len(self.ids(date_to=today)), 4)
        self.assertEqual(self.ids(date_to=yesterday), [])
        self.assertEqual(self.ids(date_from=tomorrow), [])

    def test_movement_detail(self):
        header, lines = inventory.get_movement(self.conn, self.transfer)
        self.assertEqual((header["type"], header["source_code"], header["destination_code"]),
                         (TRANSFER, "A", "B"))
        self.assertEqual([(l["sku"], l["quantity_milli"]) for l in lines], [("WID-1", 4000)])
        self.assertIsNone(inventory.get_movement(self.conn, 999))


class BalanceQueryTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.a = inventory.create_warehouse(self.conn, "A", "Warehouse A")
        self.b = inventory.create_warehouse(self.conn, "B", "Warehouse B")
        self.widget = inventory.create_product(self.conn, "WID-1", "Widget", "pcs")
        self.gadget = inventory.create_product(self.conn, "GAD-1", "Gadget", "kg")
        inventory.post_movement(self.conn, RECEIPT, [(self.widget, "6"), (self.gadget, "1.5")],
                                destination_warehouse_id=self.a)

    def test_lists_and_filters_balances(self):
        rows = inventory.list_balances(self.conn)
        self.assertEqual([(r["warehouse_code"], r["sku"], r["quantity_milli"], r["unit_of_measure"])
                          for r in rows],
                         [("A", "GAD-1", 1500, "kg"), ("A", "WID-1", 6000, "pcs")])
        self.assertEqual(len(inventory.list_balances(self.conn, warehouse_id=self.b)), 0)
        self.assertEqual([r["sku"] for r in inventory.list_balances(self.conn, product_id=self.widget)],
                         ["WID-1"])

    def test_selected_pair_without_stock_shows_zero(self):
        (row,) = inventory.list_balances(self.conn, warehouse_id=self.b, product_id=self.widget)
        self.assertEqual((row["warehouse_code"], row["sku"], row["quantity_milli"]), ("B", "WID-1", 0))
        self.assertFalse(self.balance_record_exists(self.b, self.widget))


if __name__ == "__main__":
    unittest.main()
