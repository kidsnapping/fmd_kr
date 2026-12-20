"""Read models for stock availability, the journal and document details."""
from datetime import date, timedelta

from .domain import TYPE_NAMES

BALANCE_FIELDS = """
    w.id AS warehouse_id, w.code AS warehouse_code, w.name AS warehouse_name,
    p.id AS product_id, p.sku, p.name AS product_name, p.unit_of_measure,
    COALESCE(b.quantity_milli, 0) AS quantity_milli
"""
HEADER = """
    SELECT m.id, m.type, m.posted_at, m.note, m.source_warehouse_id,
           s.code AS source_code, s.name AS source_name, m.destination_warehouse_id,
           d.code AS destination_code, d.name AS destination_name,
           (SELECT COUNT(*) FROM movement_lines WHERE movement_id = m.id) AS line_count
    FROM movements AS m
    LEFT JOIN warehouses AS s ON s.id = m.source_warehouse_id
    LEFT JOIN warehouses AS d ON d.id = m.destination_warehouse_id
"""


def get_balance(conn, warehouse_id, product_id):
    record = conn.execute(
        "SELECT quantity_milli FROM stock_balances WHERE warehouse_id = ? AND product_id = ?",
        (warehouse_id, product_id),
    ).fetchone()
    return record[0] if record else 0


def list_balances(conn, warehouse_id=None, product_id=None):
    params = {"warehouse": warehouse_id, "product": product_id}
    if warehouse_id is not None and product_id is not None:
        return conn.execute(f"""
            SELECT {BALANCE_FIELDS}
            FROM warehouses AS w CROSS JOIN products AS p
            LEFT JOIN stock_balances AS b ON (b.warehouse_id, b.product_id) = (w.id, p.id)
            WHERE w.id = :warehouse AND p.id = :product
        """, params).fetchall()

    return conn.execute(f"""
        SELECT {BALANCE_FIELDS}
        FROM stock_balances AS b
        JOIN warehouses AS w ON w.id = b.warehouse_id
        JOIN products AS p ON p.id = b.product_id
        WHERE (:warehouse IS NULL OR w.id = :warehouse)
          AND (:product IS NULL OR p.id = :product)
        ORDER BY w.code, p.sku
    """, params).fetchall()


def list_movements(conn, date_from=None, date_to=None, movement_type=None,
                   product_id=None, warehouse_id=None):
    if movement_type and movement_type not in TYPE_NAMES:
        raise ValueError(f"неизвестный вид операции {movement_type!r}")
    day_after = None
    if date_to is not None and date_to < date.max:
        day_after = (date_to + timedelta(days=1)).isoformat()

    filters = (
        ("m.posted_at >= :since", "since", date_from.isoformat() if date_from else None),
        ("m.posted_at < :until", "until", day_after),
        ("m.type = :kind", "kind", movement_type or None),
        ("m.id IN (SELECT movement_id FROM movement_lines WHERE product_id = :product)",
         "product", product_id),
        (":warehouse IN (m.source_warehouse_id, m.destination_warehouse_id)",
         "warehouse", warehouse_id),
    )
    clauses = [condition for condition, _, value in filters if value is not None]
    params = {name: value for _, name, value in filters if value is not None}
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return conn.execute(HEADER + where + " ORDER BY m.posted_at DESC, m.id DESC", params).fetchall()


def get_movement(conn, movement_id):
    header = conn.execute(HEADER + " WHERE m.id = ?", (movement_id,)).fetchone()
    if header is None:
        return None
    lines = conn.execute("""
        SELECT l.product_id, p.sku, p.name, p.unit_of_measure, l.quantity_milli
        FROM movement_lines AS l JOIN products AS p ON p.id = l.product_id
        WHERE l.movement_id = ? ORDER BY l.rowid
    """, (movement_id,)).fetchall()
    return header, lines
