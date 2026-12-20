-- 01. Отбор документов по виду операции и полуоткрытому интервалу дат.
SELECT id, posted_at
FROM movements
WHERE type = :kind AND posted_at >= :start AND posted_at < :stop
ORDER BY posted_at, id;

-- 02. Отбор артикулов по префиксу.
SELECT sku, name FROM products WHERE sku LIKE :prefix ORDER BY sku;

-- 03. Маршрут документа. Для отсутствующей стороны остаётся NULL.
SELECT m.id, sender.code AS source, receiver.code AS target
FROM movements AS m
LEFT JOIN warehouses AS sender ON sender.id = m.source_warehouse_id
LEFT JOIN warehouses AS receiver ON receiver.id = m.destination_warehouse_id
ORDER BY m.id;

-- 04. Состав документа с артикулами из справочника.
SELECT p.sku, l.quantity_milli
FROM products AS p JOIN movement_lines AS l ON l.product_id = p.id
WHERE l.movement_id = :number ORDER BY p.sku;

-- 05. Остатки всех товаров на складе, включая отсутствующие пары.
WITH selected_store AS (
    SELECT id FROM warehouses WHERE code = :code
)
SELECT p.sku, COALESCE(b.quantity_milli, 0) AS balance
FROM selected_store AS s CROSS JOIN products AS p
LEFT JOIN stock_balances AS b ON (b.warehouse_id, b.product_id) = (s.id, p.id)
ORDER BY p.sku;

-- 06. Группировка документов по видам.
SELECT type, COUNT(id) AS documents FROM movements GROUP BY type ORDER BY type;

-- 07. Частота перемещений каждого артикула.
SELECT p.sku, COUNT(l.movement_id) AS transfers
FROM movements AS m JOIN movement_lines AS l ON l.movement_id = m.id
JOIN products AS p ON p.id = l.product_id
WHERE m.type = 'transfer' GROUP BY p.sku ORDER BY transfers DESC, p.sku;

-- 08. Количество позиций ниже порога и дефицит на каждом складе.
WITH quantities AS (
    SELECT w.code, COALESCE(b.quantity_milli, 0) AS available
    FROM warehouses AS w CROSS JOIN products AS p
    LEFT JOIN stock_balances AS b ON (b.warehouse_id, b.product_id) = (w.id, p.id)
)
SELECT code, COUNT(*) AS short_items, SUM(:minimum - available) AS shortage_milli
FROM quantities WHERE available < :minimum GROUP BY code ORDER BY short_items DESC, code;

-- 09. Товары, для которых отсутствуют строки документов.
SELECT p.sku FROM products AS p WHERE NOT EXISTS (
    SELECT 1 FROM movement_lines AS l WHERE l.product_id = p.id
) ORDER BY p.sku;

-- 10. Склады, хотя бы раз выступавшие отправителем в перемещении.
SELECT w.code FROM warehouses AS w WHERE EXISTS (
    SELECT 1 FROM movements AS m WHERE m.type = 'transfer' AND m.source_warehouse_id = w.id
) ORDER BY w.code;

-- 11. Добавление пробного склада.
INSERT INTO warehouses (code, name) VALUES (:new_code, :new_name);

-- 12. Переименование пробного склада.
UPDATE warehouses SET name = :renamed WHERE code = :new_code;
