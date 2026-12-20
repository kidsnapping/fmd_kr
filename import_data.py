import csv
import json
import sqlite3
from datetime import datetime

from stockapp import inventory as stock
from stockapp.db import read_snapshot, write_transaction
from stockapp.domain import STAMP_FORMAT

TABLES = ("products", "warehouses", "movements", "movement_lines", "stock_balances")
ROW_ERRORS = (ValueError, KeyError, TypeError, sqlite3.IntegrityError, stock.ValidationError)


def text(value):
    if isinstance(value, str) and value.strip():
        return value.strip()
    raise ValueError("ожидалась непустая строка")


def save_product(conn, item):
    sku, name, unit = (text(item[key]) for key in ("article", "title", "unit"))
    saved = conn.execute("SELECT name, unit_of_measure FROM products WHERE sku = ?", (sku,)).fetchone()
    if saved is None:
        stock.create_product(conn, sku, name, unit)
    elif tuple(saved) != (name, unit):
        raise ValueError(f"конфликт артикула {sku}")


def save_warehouse(conn, item):
    code, name = map(text, item)
    saved = conn.execute("SELECT name FROM warehouses WHERE code = ?", (code,)).fetchone()
    if saved is None:
        stock.create_warehouse(conn, code, name)
    elif saved["name"] != name:
        raise ValueError(f"конфликт кода {code}")


def resolve(conn, table, column, value):
    key = text(value)
    saved = conn.execute(f"SELECT id FROM {table} WHERE {column} = ?", (key,)).fetchone()
    if saved is None:
        raise ValueError(f"неизвестная ссылка {key}")
    return saved["id"]


def save_document(conn, item):
    number = item["number"]
    if type(number) is not int or not 0 < number < 10**18:
        raise ValueError("неверный номер документа")
    posted_at = datetime.strptime(item["time"], "%Y-%m-%dT%H:%M:%SZ").strftime(STAMP_FORMAT)
    kind = text(item["kind"])
    edges = [
        resolve(conn, "warehouses", "code", item[key]) if item.get(key) is not None else None
        for key in ("source", "target")
    ]
    note = text(item["note"]) if item.get("note") is not None else None
    lines = [
        (resolve(conn, "products", "sku", line["article"]), text(line["amount"]))
        for line in item["lines"]
    ]

    current = stock.get_movement(conn, number)
    if current is None:
        stock.post_movement(conn, kind, lines, *edges, note=note,
                            document_id=number, posted_at=posted_at)
        return

    header, rows = current
    header_fields = ("type", "posted_at", "source_warehouse_id", "destination_warehouse_id", "note")
    saved_header = tuple(header[key] for key in header_fields)
    existing_lines = sorted((row["product_id"], row["quantity_milli"]) for row in rows)
    incoming_lines = sorted((product_id, stock.parse_quantity(amount)) for product_id, amount in lines)
    if saved_header != (kind, posted_at, *edges, note) or incoming_lines != existing_lines:
        raise ValueError(f"конфликт документа {number}")


def read_rows(conn, rows, name, action, errors, start=1):
    for position, row in enumerate(rows, start=start):
        try:
            with write_transaction(conn):
                action(conn, row)
        except ROW_ERRORS as error:
            errors.append({"source": name, "position": position, "reason": str(error)})


def load(conn, folder):
    bundle = json.loads((folder / "stock.json").read_text(encoding="utf-8"))
    errors = []
    with (folder / "products.csv").open(newline="", encoding="utf-8-sig") as source:
        read_rows(conn, csv.DictReader(source), "products.csv", save_product, errors, start=2)
    read_rows(conn, bundle["stores"].items(), "stock.json/stores", save_warehouse, errors)
    read_rows(conn, bundle["documents"], "stock.json/documents", save_document, errors)
    with read_snapshot(conn):
        counts = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in TABLES}
    return {"counts": counts, "total": sum(counts.values()), "errors": errors}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def export(conn, path):
    with read_snapshot(conn):
        data = {
            "movements": [dict(row) for row in conn.execute("SELECT * FROM movements ORDER BY id")],
            "movement_lines": [dict(row) for row in conn.execute(
                "SELECT * FROM movement_lines ORDER BY movement_id, product_id"
            )],
        }
    write_json(path, data)
    restored = json.loads(path.read_text(encoding="utf-8"))
    if restored != data:
        raise ValueError("Ошибка обратного чтения")
    return restored
