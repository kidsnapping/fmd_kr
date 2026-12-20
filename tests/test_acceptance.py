from __future__ import annotations

from stockapp import db, inventory
from stockapp.inventory import ISSUE, RECEIPT, TRANSFER, format_quantity

from .helpers import DatabaseTestCase


class AcceptanceCriteria(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.warehouse_a = inventory.create_warehouse(self.conn, "A", "Warehouse A")
        self.warehouse_b = inventory.create_warehouse(self.conn, "B", "Warehouse B")
        self.widget = inventory.create_product(self.conn, "WID-1", "Widget", "pcs")
        self.gadget = inventory.create_product(self.conn, "GAD-1", "Gadget", "kg")

    def receive(self, product, quantity, warehouse=None):
        return inventory.post_movement(
            self.conn, RECEIPT, [(product, quantity)],
            destination_warehouse_id=warehouse or self.warehouse_a,
        )

    def test_1_receive_transfer_issue(self):
        receipt = self.receive(self.widget, "10")
        transfer = inventory.post_movement(
            self.conn, TRANSFER, [(self.widget, "4")],
            source_warehouse_id=self.warehouse_a, destination_warehouse_id=self.warehouse_b,
        )
        issue = inventory.post_movement(
            self.conn, ISSUE, [(self.widget, "3")], source_warehouse_id=self.warehouse_b,
        )

        self.assertEqual(format_quantity(self.balance(self.warehouse_a, self.widget)), "6")
        self.assertEqual(format_quantity(self.balance(self.warehouse_b, self.widget)), "1")
        history = inventory.list_movements(self.conn)
        self.assertEqual([m["id"] for m in history], [issue, transfer, receipt])
        self.assertEqual([m["type"] for m in history], [ISSUE, TRANSFER, RECEIPT])

    def test_2_transfer_more_than_source_holds_is_rejected(self):
        self.receive(self.widget, "5")
        movements, lines = self.count("movements"), self.count("movement_lines")

        with self.assertRaises(inventory.ValidationError) as caught:
            inventory.post_movement(
                self.conn, TRANSFER, [(self.widget, "5.001")],
                source_warehouse_id=self.warehouse_a, destination_warehouse_id=self.warehouse_b,
            )

        (problem,) = caught.exception.problems
        self.assertEqual(problem.product, "WID-1 (Widget)")
        self.assertIn("недостаточно товара на складе A", problem.message)
        self.assertEqual(self.count("movements"), movements)
        self.assertEqual(self.count("movement_lines"), lines)
        self.assertEqual(self.balance(self.warehouse_a, self.widget), 5000)
        self.assertFalse(self.balance_record_exists(self.warehouse_b, self.widget))

    def test_3_multi_line_issue_with_one_short_line_rejects_both_lines(self):
        inventory.post_movement(
            self.conn, RECEIPT, [(self.widget, "10"), (self.gadget, "2")],
            destination_warehouse_id=self.warehouse_a,
        )
        movements = self.count("movements")

        with self.assertRaises(inventory.ValidationError) as caught:
            inventory.post_movement(
                self.conn, ISSUE, [(self.widget, "4"), (self.gadget, "3")],
                source_warehouse_id=self.warehouse_a,
            )

        (problem,) = caught.exception.problems
        self.assertEqual(problem.line, 2)
        self.assertEqual(problem.product, "GAD-1 (Gadget)")
        self.assertIn("недостаточно товара", problem.message)
        self.assertIn("доступно 2 kg, запрошено 3 kg", problem.message)
        self.assertEqual(self.balance(self.warehouse_a, self.widget), 10000)
        self.assertEqual(self.balance(self.warehouse_a, self.gadget), 2000)
        self.assertEqual(self.count("movements"), movements)

    def test_4_concurrent_issues_exceeding_stock(self):
        for attempt in range(25):
            product = inventory.create_product(self.conn, f"RACE-{attempt}", "Race item", "pcs")
            self.receive(product, "10")

            results = self.run_concurrently(2, lambda conn, _index: inventory.post_movement(
                conn, ISSUE, [(product, "6")], source_warehouse_id=self.warehouse_a))

            posted = [r for r in results if isinstance(r, int)]
            rejected = [r for r in results if isinstance(r, inventory.ValidationError)]
            self.assertEqual(len(posted), 1, results)
            self.assertEqual(len(rejected), 1, results)
            self.assertEqual(self.balance(self.warehouse_a, product), 4000)

    def test_4_many_concurrent_issues_never_go_negative(self):
        self.receive(self.widget, "10")

        results = self.run_concurrently(30, lambda conn, _index: inventory.post_movement(
            conn, ISSUE, [(self.widget, "1")], source_warehouse_id=self.warehouse_a))

        posted = [r for r in results if isinstance(r, int)]
        rejected = [r for r in results if isinstance(r, inventory.ValidationError)]
        self.assertEqual((len(posted), len(rejected)), (10, 20), results)
        self.assertEqual(self.balance(self.warehouse_a, self.widget), 0)

    def test_4_concurrent_transfers_and_issues_from_one_source(self):
        self.receive(self.widget, "10")

        def action(conn, index):
            if index % 2:
                return inventory.post_movement(
                    conn, ISSUE, [(self.widget, "3")], source_warehouse_id=self.warehouse_a)
            return inventory.post_movement(
                conn, TRANSFER, [(self.widget, "3")],
                source_warehouse_id=self.warehouse_a, destination_warehouse_id=self.warehouse_b)

        results = self.run_concurrently(10, action)

        posted = [r for r in results if isinstance(r, int)]
        self.assertEqual(len(posted), 3, results)
        self.assertEqual(self.balance(self.warehouse_a, self.widget), 1000)
        transfers = self.conn.execute(
            "SELECT count(*) FROM movements WHERE type = 'transfer'").fetchone()[0]
        self.assertEqual(self.balance(self.warehouse_b, self.widget), 3000 * transfers)

    def test_5_data_persists_after_reopening_the_database(self):
        self.receive(self.widget, "10")
        inventory.post_movement(
            self.conn, TRANSFER, [(self.widget, "4")],
            source_warehouse_id=self.warehouse_a, destination_warehouse_id=self.warehouse_b,
        )
        self.conn.close()

        db.init_db(self.db_path)
        conn = db.connect(self.db_path)
        self.addCleanup(conn.close)
        self.assertEqual([p["sku"] for p in inventory.list_products(conn)], ["GAD-1", "WID-1"])
        self.assertEqual([w["code"] for w in inventory.list_warehouses(conn)], ["A", "B"])
        self.assertEqual([m["type"] for m in inventory.list_movements(conn)], [TRANSFER, RECEIPT])
        self.assertEqual(inventory.get_balance(conn, self.warehouse_a, self.widget), 6000)
        self.assertEqual(inventory.get_balance(conn, self.warehouse_b, self.widget), 4000)
