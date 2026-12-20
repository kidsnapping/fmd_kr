BEGIN;

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE CHECK (length(trim(sku)) > 0),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    unit_of_measure TEXT NOT NULL CHECK (length(trim(unit_of_measure)) > 0)
) STRICT;

CREATE TABLE IF NOT EXISTS warehouses (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE CHECK (length(trim(code)) > 0),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0)
) STRICT;

CREATE TABLE IF NOT EXISTS movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    posted_at TEXT NOT NULL,
    source_warehouse_id INTEGER REFERENCES warehouses (id),
    destination_warehouse_id INTEGER REFERENCES warehouses (id),
    note TEXT,
    CONSTRAINT valid_route CHECK (CASE type
        WHEN 'receipt' THEN source_warehouse_id IS NULL AND destination_warehouse_id IS NOT NULL
        WHEN 'issue' THEN source_warehouse_id IS NOT NULL AND destination_warehouse_id IS NULL
        WHEN 'transfer' THEN source_warehouse_id IS NOT NULL
            AND destination_warehouse_id IS NOT NULL
            AND source_warehouse_id <> destination_warehouse_id
        ELSE 0
    END)
) STRICT;

CREATE TABLE IF NOT EXISTS movement_lines (
    movement_id INTEGER NOT NULL REFERENCES movements (id),
    product_id INTEGER NOT NULL REFERENCES products (id),
    quantity_milli INTEGER NOT NULL CHECK (quantity_milli BETWEEN 1 AND 999999999999999),
    PRIMARY KEY (movement_id, product_id)
) STRICT;

CREATE TABLE IF NOT EXISTS stock_balances (
    warehouse_id INTEGER NOT NULL REFERENCES warehouses (id),
    product_id INTEGER NOT NULL REFERENCES products (id),
    quantity_milli INTEGER NOT NULL CHECK (quantity_milli BETWEEN 0 AND 999999999999999),
    PRIMARY KEY (warehouse_id, product_id)
) STRICT;

CREATE INDEX IF NOT EXISTS movements_posted_at ON movements (posted_at);
CREATE INDEX IF NOT EXISTS movements_source ON movements (source_warehouse_id);
CREATE INDEX IF NOT EXISTS movements_destination ON movements (destination_warehouse_id);
CREATE INDEX IF NOT EXISTS movement_lines_product ON movement_lines (product_id);
CREATE INDEX IF NOT EXISTS stock_balances_product ON stock_balances (product_id);

CREATE TRIGGER IF NOT EXISTS movements_read_only_update
BEFORE UPDATE ON movements
BEGIN
    SELECT RAISE(ABORT, 'проведённые документы доступны только для чтения');
END;

CREATE TRIGGER IF NOT EXISTS movements_read_only_delete
BEFORE DELETE ON movements
BEGIN
    SELECT RAISE(ABORT, 'проведённые документы доступны только для чтения');
END;

CREATE TRIGGER IF NOT EXISTS movement_lines_read_only_update
BEFORE UPDATE ON movement_lines
BEGIN
    SELECT RAISE(ABORT, 'проведённые документы доступны только для чтения');
END;

CREATE TRIGGER IF NOT EXISTS movement_lines_read_only_delete
BEFORE DELETE ON movement_lines
BEGIN
    SELECT RAISE(ABORT, 'проведённые документы доступны только для чтения');
END;

COMMIT;
