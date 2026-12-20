from __future__ import annotations

import re
import unittest
from datetime import date, timedelta

from stockapp import inventory
from stockapp.web import App

from .helpers import DatabaseTestCase, WebClient


def cells(body: str) -> list:
    tbody = re.search(r"<tbody>(.*?)</tbody>", body, re.S)
    if tbody is None:
        return []
    rows = re.findall(r"<tr>(.*?)</tr>", tbody.group(1), re.S)
    return [[re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            for row in rows]


class WebTestCase(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.client = WebClient(App(self.db_path))

    def create(self, path, **fields):
        response = self.client.post(path, fields)
        self.assertEqual(response.status, 303, response.body)
        return response

    def post_movement(self, movement_type, lines, source="", destination="", note=""):
        return self.client.post("/movements/new", {
            "type": movement_type,
            "source_warehouse_id": str(source),
            "destination_warehouse_id": str(destination),
            "product_id": [str(product) for product, _ in lines],
            "quantity": [quantity for _, quantity in lines],
            "note": note,
            "action": "post",
        })

    def posted_id(self, response) -> int:
        self.assertEqual(response.status, 303, response.body)
        location = response.headers["Location"]
        match = re.fullmatch(r"/movements/new\?posted=(\d+)", location)
        self.assertIsNotNone(match, location)
        return int(match.group(1))


class CatalogPageTests(WebTestCase):
    def test_products_list_create_edit_and_search(self):
        self.create("/products/new", sku="WID-1", name="Widget", unit_of_measure="pcs")
        self.create("/products/new", sku="BOLT-10", name="Hex bolt", unit_of_measure="box")
        widget = inventory.list_products(self.conn, "WID-1")[0]["id"]

        page = self.client.get(f"/products/{widget}/edit")
        self.assertEqual(page.status, 200)
        self.assertIn('value="WID-1"', page.body)
        self.create(f"/products/{widget}/edit", sku="WID-1", name="Blue widget", unit_of_measure="pcs")

        listing = self.client.get("/products")
        self.assertEqual(cells(listing.body), [["BOLT-10", "Hex bolt", "box", "Изменить"],
                                               ["WID-1", "Blue widget", "pcs", "Изменить"]])
        self.assertEqual(cells(self.client.get("/products?q=bolt").body)[0][0], "BOLT-10")
        self.assertEqual(cells(self.client.get("/products?q=blue").body)[0][0], "WID-1")
        self.assertEqual(len(cells(self.client.get("/products?q=wid-").body)), 1)
        self.assertIn("Нет товаров по запросу", self.client.get("/products?q=zzz").body)

    def test_duplicate_sku_and_missing_fields_are_explained(self):
        self.create("/products/new", sku="WID-1", name="Widget", unit_of_measure="pcs")
        response = self.client.post("/products/new",
                                    {"sku": "WID-1", "name": "Other", "unit_of_measure": "pcs"})
        self.assertEqual(response.status, 422)
        self.assertIn("Артикул &quot;WID-1&quot; уже используется", response.body)
        response = self.client.post("/products/new", {"sku": "", "name": "", "unit_of_measure": ""})
        self.assertIn("Заполните поле «Единица измерения»", response.body)
        self.assertEqual(self.count("products"), 1)

    def test_warehouses_list_create_edit(self):
        self.create("/warehouses/new", code="A", name="Main")
        warehouse = inventory.list_warehouses(self.conn)[0]["id"]
        self.create(f"/warehouses/{warehouse}/edit", code="A", name="Main warehouse")
        self.assertEqual(cells(self.client.get("/warehouses").body), [["A", "Main warehouse", "Изменить"]])
        response = self.client.post("/warehouses/new", {"code": "A", "name": "Dup"})
        self.assertEqual(response.status, 422)
        self.assertEqual(self.client.get("/warehouses/999/edit").status, 404)

    def test_output_is_escaped(self):
        self.create("/products/new", sku="<b>X</b>", name="<script>alert(1)</script>",
                    unit_of_measure="pcs")
        body = self.client.get("/products").body
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)


class MovementPageTests(WebTestCase):
    def setUp(self):
        super().setUp()
        self.a = inventory.create_warehouse(self.conn, "A", "Warehouse A")
        self.b = inventory.create_warehouse(self.conn, "B", "Warehouse B")
        self.widget = inventory.create_product(self.conn, "WID-1", "Widget", "pcs")
        self.gadget = inventory.create_product(self.conn, "GAD-1", "Gadget", "kg")

    def test_new_movement_form(self):
        body = self.client.get("/movements/new").body
        for text in ('name="type"', 'name="source_warehouse_id"',
                     'name="destination_warehouse_id"', 'name="product_id"',
                     'name="quantity"', 'id="add-line"', "WID-1 — Widget (pcs)", "A — Warehouse A"):
            self.assertIn(text, body)

    def test_success_shows_movement_id(self):
        movement_id = self.posted_id(self.post_movement(
            "receipt", [(self.widget, "10"), (self.gadget, "2.5")], destination=self.a))
        page = self.client.get(f"/movements/new?posted={movement_id}")
        self.assertIn(f"Документ <a href=\"/movements/{movement_id}\"><strong>#{movement_id}</strong></a> проведён.",
                      page.body)
        self.assertEqual(self.balance(self.a, self.gadget), 2500)

    def test_acceptance_1_through_the_ui(self):
        self.posted_id(self.post_movement("receipt", [(self.widget, "10")], destination=self.a))
        self.posted_id(self.post_movement("transfer", [(self.widget, "4")], source=self.a,
                                          destination=self.b))
        self.posted_id(self.post_movement("issue", [(self.widget, "3")], source=self.b))
        rows = cells(self.client.get(f"/balances?product_id={self.widget}").body)
        self.assertEqual(rows, [["WID-1", "Widget", "A — Warehouse A", "6", "pcs"],
                                ["WID-1", "Widget", "B — Warehouse B", "1", "pcs"]])
        history = cells(self.client.get("/movements").body)
        self.assertEqual([row[2] for row in history], ["Расход", "Перемещение", "Приход"])

    def test_failure_shows_product_and_reason_and_changes_nothing(self):
        self.posted_id(self.post_movement(
            "receipt", [(self.widget, "10"), (self.gadget, "2")], destination=self.a))
        response = self.post_movement("issue", [(self.widget, "4"), (self.gadget, "3")],
                                      source=self.a)
        self.assertEqual(response.status, 422)
        self.assertIn("Документ отклонён", response.body)
        self.assertIn("Строка 2, товар GAD-1 (Gadget): недостаточно товара на складе A: "
                      "доступно 2 kg, запрошено 3 kg", response.body)
        self.assertEqual(self.count("movements"), 1)
        self.assertEqual(self.balance(self.a, self.widget), 10000)
        self.assertEqual(self.balance(self.a, self.gadget), 2000)

        self.assertIn('<option value="issue" selected>', response.body)
        self.assertIn('value="3"', response.body)

    def test_blank_lines_are_ignored_and_line_numbers_match_the_form(self):
        response = self.post_movement(
            "receipt", [("", ""), (self.widget, "1"), ("", ""), (self.gadget, "0")],
            destination=self.a)
        self.assertEqual(response.status, 422)
        self.assertIn("Строка 2, товар GAD-1 (Gadget): количество должно быть больше нуля",
                      response.body)
        self.assertEqual(len(re.findall(r'name="quantity"', response.body)), 3)

    def test_no_lines(self):
        response = self.post_movement("receipt", [("", "")], destination=self.a)
        self.assertEqual(response.status, 422)
        self.assertIn("Документ должен содержать хотя бы одну позицию", response.body)

    def test_warehouse_errors_are_specific(self):
        response = self.post_movement("transfer", [(self.widget, "1")], source=self.a,
                                      destination=self.a)
        self.assertIn("Склады отправителя и получателя должны различаться", response.body)
        response = self.post_movement("receipt", [(self.widget, "1")], source=self.a,
                                      destination=self.b)
        self.assertIn("При операции «Приход» поле «Склад-отправитель» не заполняется", response.body)
        self.assertEqual(self.count("movements"), 0)

    def test_add_line_without_javascript(self):
        response = self.client.post("/movements/new", {
            "type": "receipt", "destination_warehouse_id": str(self.a),
            "product_id": [str(self.widget)], "quantity": ["1"], "action": "add_line",
        })
        self.assertEqual(response.status, 200)
        self.assertEqual(len(re.findall(r'name="quantity"', response.body)), 3)
        self.assertEqual(self.count("movements"), 0)

    def test_balances_page(self):
        self.posted_id(self.post_movement("receipt", [(self.widget, "1.25")], destination=self.a))
        self.assertEqual(cells(self.client.get("/balances").body),
                         [["WID-1", "Widget", "A — Warehouse A", "1,25", "pcs"]])
        self.assertEqual(cells(self.client.get(f"/balances?warehouse_id={self.b}").body), [])

        page = self.client.get(f"/balances?warehouse_id={self.b}&product_id={self.gadget}")
        self.assertEqual(cells(page.body), [["GAD-1", "Gadget", "B — Warehouse B", "0", "kg"]])
        self.assertIn("Неверный фильтр", self.client.get("/balances?warehouse_id=x").body)

    def test_history_filters_and_detail(self):
        receipt = self.posted_id(self.post_movement(
            "receipt", [(self.widget, "10"), (self.gadget, "2")], destination=self.a))
        gadgets = self.posted_id(self.post_movement("receipt", [(self.gadget, "5")],
                                                    destination=self.b))
        transfer = self.posted_id(self.post_movement(
            "transfer", [(self.widget, "4"), (self.gadget, "1")], source=self.a,
            destination=self.b, note="Rebalance <stock>"))

        def ids(query=""):
            return [int(row[0].lstrip("#")) for row in cells(self.client.get(f"/movements?{query}").body)]

        self.assertEqual(ids(), [transfer, gadgets, receipt])
        self.assertEqual(ids("type=receipt"), [gadgets, receipt])
        self.assertEqual(ids(f"product_id={self.widget}"), [transfer, receipt])

        self.assertEqual(ids(f"warehouse_id={self.a}"), [transfer, receipt])
        self.assertEqual(ids(f"warehouse_id={self.b}"), [transfer, gadgets])
        today = date.fromisoformat(inventory.list_movements(self.conn)[0]["posted_at"][:10])
        self.assertEqual(len(ids(f"date_from={today}&date_to={today}")), 3)
        self.assertEqual(ids(f"date_to={today - timedelta(days=1)}"), [])
        self.assertIn("Начальная дата не может быть позже конечной",
                      self.client.get(f"/movements?date_from={today}&date_to={today - timedelta(days=1)}").body)
        self.assertIn("должна быть датой", self.client.get("/movements?date_from=soon").body)

        detail = self.client.get(f"/movements/{transfer}")
        self.assertEqual(detail.status, 200)
        for text in (f"Документ #{transfer}", "<dd>Перемещение</dd>",
                     "<dt>Склад-отправитель</dt><dd>A — Warehouse A</dd>",
                     "<dt>Склад-получатель</dt><dd>B — Warehouse B</dd>",
                     "Rebalance &lt;stock&gt;", " UTC</dd>"):
            self.assertIn(text, detail.body)
        self.assertEqual(cells(detail.body), [["WID-1", "Widget", "4", "pcs"],
                                              ["GAD-1", "Gadget", "1", "kg"]])
        self.assertEqual(self.client.get("/movements/999").status, 404)

    def test_posted_movements_cannot_be_changed_through_the_ui(self):
        movement_id = self.posted_id(self.post_movement("receipt", [(self.widget, "1")],
                                                        destination=self.a))
        response = self.client.post(f"/movements/{movement_id}", {"note": "changed"})
        self.assertEqual(response.status, 405)
        self.assertNotIn("Изменить", cells(self.client.get(f"/movements/{movement_id}").body)[0])

    def test_cross_site_posts_are_refused(self):
        response = self.client.request(
            "POST", "/warehouses/new", form={"code": "X", "name": "X"},
            headers={"Origin": "https://evil.example", "Host": "127.0.0.1"})
        self.assertEqual(response.status, 403)
        response = self.client.request(
            "POST", "/warehouses/new", form={"code": "X", "name": "X"},
            headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(response.status, 403)
        self.assertEqual(self.count("warehouses"), 2)

    def test_unknown_page(self):
        self.assertEqual(self.client.get("/nope").status, 404)
        self.assertEqual(self.client.get("/").status, 303)


if __name__ == "__main__":
    unittest.main()
