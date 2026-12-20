from contextlib import closing

from stockapp.db import connect, read_snapshot

SCHEMA = """
CREATE TABLE dim_day (day TEXT PRIMARY KEY) STRICT;
CREATE TABLE dim_product (
    id INTEGER PRIMARY KEY, sku TEXT NOT NULL UNIQUE, unit TEXT NOT NULL
) STRICT;
CREATE TABLE dim_store (id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE) STRICT;
CREATE TABLE fact_line (
    movement_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL REFERENCES dim_product (id),
    day TEXT NOT NULL REFERENCES dim_day (day),
    store_id INTEGER NOT NULL REFERENCES dim_store (id),
    transferred INTEGER NOT NULL CHECK (transferred >= 0),
    issued INTEGER NOT NULL CHECK (issued >= 0),
    PRIMARY KEY (movement_id, product_id)
) STRICT;
"""

FACT_SOURCE = """
    SELECT m.id, l.product_id, substr(m.posted_at, 1, 10),
           coalesce(m.source_warehouse_id, m.destination_warehouse_id),
           iif(m.type = 'transfer', l.quantity_milli, 0),
           iif(m.type = 'issue', l.quantity_milli, 0)
    FROM movement_lines AS l JOIN movements AS m ON m.id = l.movement_id
"""

REPORTS = {
    "daily": """
        SELECT d.day, p.unit, sum(f.transferred) AS transferred, sum(f.issued) AS issued
        FROM fact_line AS f JOIN dim_day AS d ON d.day = f.day
        JOIN dim_product AS p ON p.id = f.product_id
        GROUP BY d.day, p.unit ORDER BY d.day, p.unit
    """,
    "frequency": """
        SELECT p.sku, count(*) AS transfers
        FROM fact_line AS f JOIN dim_product AS p ON p.id = f.product_id
        WHERE f.transferred > 0 GROUP BY p.sku ORDER BY transfers DESC, p.sku
    """,
    "shares": """
        WITH outflow AS (
            SELECT s.code, p.unit, sum(f.transferred) AS transferred, sum(f.issued) AS issued
            FROM fact_line AS f JOIN dim_store AS s ON s.id = f.store_id
            JOIN dim_product AS p ON p.id = f.product_id GROUP BY s.code, p.unit
        )
        SELECT *, round(100.0 * transferred / nullif(transferred + issued, 0), 2) AS percent
        FROM outflow ORDER BY code, unit
    """,
    "totals": """
        SELECT p.unit, count(*) AS facts, sum(f.transferred) AS transferred, sum(f.issued) AS issued
        FROM fact_line AS f JOIN dim_day AS d ON d.day = f.day
        JOIN dim_product AS p ON p.id = f.product_id
        JOIN dim_store AS s ON s.id = f.store_id GROUP BY p.unit ORDER BY p.unit
    """,
}

SOURCE_TOTALS = """
    SELECT p.unit_of_measure, count(*),
           coalesce(sum(l.quantity_milli) FILTER (WHERE m.type = 'transfer'), 0),
           coalesce(sum(l.quantity_milli) FILTER (WHERE m.type = 'issue'), 0)
    FROM movement_lines AS l JOIN movements AS m ON m.id = l.movement_id
    JOIN products AS p ON p.id = l.product_id GROUP BY p.unit_of_measure ORDER BY 1
"""


def analytics(conn):
    with closing(connect(":memory:")) as mart:
        mart.executescript(SCHEMA)
        with read_snapshot(conn):
            mart.executemany("INSERT INTO dim_day VALUES (?)", conn.execute(
                "SELECT DISTINCT substr(posted_at, 1, 10) FROM movements"
            ))
            mart.executemany("INSERT INTO dim_product VALUES (?, ?, ?)", conn.execute(
                "SELECT id, sku, unit_of_measure FROM products"
            ))
            mart.executemany("INSERT INTO dim_store VALUES (?, ?)", conn.execute(
                "SELECT id, code FROM warehouses"
            ))
            mart.executemany("INSERT INTO fact_line VALUES (?, ?, ?, ?, ?, ?)", conn.execute(FACT_SOURCE))
            expected = [tuple(row) for row in conn.execute(SOURCE_TOTALS)]
            count = conn.execute("SELECT count(*) FROM movement_lines").fetchone()[0]

        result = {name: [dict(row) for row in mart.execute(query)] for name, query in REPORTS.items()}
        totals = result["totals"]
        actual = [(row["unit"], row["facts"], row["transferred"], row["issued"]) for row in totals]
        if expected != actual or count != sum(row["facts"] for row in totals):
            raise ValueError("Итоги не совпадают с исходными документами")
        return result
