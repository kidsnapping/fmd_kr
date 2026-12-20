"""The shared product and warehouse directories."""
from dataclasses import dataclass
import sqlite3

from .db import write_transaction
from .domain import NotFoundError, Problem, ValidationError, clean_text


@dataclass(frozen=True)
class Directory:
    table: str
    label: str
    fields: tuple

    def find(self, connection, record_id):
        return connection.execute(
            f"SELECT * FROM {self.table} WHERE id = ?", (record_id,)
        ).fetchone()

    def save(self, connection, record_id, *raw):
        values = tuple(map(clean_text, raw))
        missing = [
            Problem(f"Заполните поле «{label}»", field=column)
            for (column, label), value in zip(self.fields, values) if not value
        ]
        if missing:
            raise ValidationError(missing)

        columns = [column for column, _ in self.fields]
        key, key_label = self.fields[0]
        try:
            with write_transaction(connection):
                if record_id is None:
                    params = ", ".join("?" for _ in columns)
                    result = connection.execute(
                        f"INSERT INTO {self.table} ({', '.join(columns)}) VALUES ({params})",
                        values,
                    )
                    return result.lastrowid

                assignments = ", ".join(f"{column} = ?" for column in columns)
                result = connection.execute(
                    f"UPDATE {self.table} SET {assignments} WHERE id = ?",
                    (*values, record_id),
                )
                if not result.rowcount:
                    raise NotFoundError(f"{self.label} {record_id} не найден")
        except sqlite3.IntegrityError as error:
            if error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                raise
            raise ValidationError([
                Problem(f'{key_label} "{values[0]}" уже используется', field=key)
            ]) from error


PRODUCTS = Directory("products", "товар", (
    ("sku", "Артикул"), ("name", "Название"), ("unit_of_measure", "Единица измерения"),
))
WAREHOUSES = Directory("warehouses", "склад", (("code", "Код"), ("name", "Название")))


def create_product(conn, sku, name, unit_of_measure):
    return PRODUCTS.save(conn, None, sku, name, unit_of_measure)


def update_product(conn, product_id, sku, name, unit_of_measure):
    PRODUCTS.save(conn, product_id, sku, name, unit_of_measure)


def get_product(conn, product_id):
    return PRODUCTS.find(conn, product_id)


def list_products(conn, search=None):
    return conn.execute(
        """SELECT * FROM products
           WHERE instr(fold(sku), :term) > 0 OR instr(fold(name), :term) > 0
           ORDER BY sku, id""",
        {"term": clean_text(search).casefold()},
    ).fetchall()


def create_warehouse(conn, code, name):
    return WAREHOUSES.save(conn, None, code, name)


def update_warehouse(conn, warehouse_id, code, name):
    WAREHOUSES.save(conn, warehouse_id, code, name)


def get_warehouse(conn, warehouse_id):
    return WAREHOUSES.find(conn, warehouse_id)


def list_warehouses(conn):
    return conn.execute("SELECT * FROM warehouses ORDER BY code, id").fetchall()
