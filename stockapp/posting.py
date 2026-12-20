"""Validate a document, then publish its journal entries and stock changes."""
from dataclasses import dataclass
from datetime import datetime, timezone

from .catalog import get_product, get_warehouse
from .db import write_transaction
from .domain import (
    MAX_QUANTITY_MILLI, NEEDED_ROLES, STAMP_FORMAT, TYPE_NAMES, Problem, ValidationError,
    clean_text, format_quantity, parse_id, parse_quantity,
)
from .reads import get_balance


@dataclass(frozen=True)
class StockLine:
    product_id: int
    label: str
    quantity: int


def resolve_warehouse(conn, role, value, kind, problems):
    labels = {"source": "Склад-отправитель", "destination": "Склад-получатель"}
    label = labels[role]
    field = f"{role}_warehouse_id"
    try:
        key = parse_id(value)
    except ValueError:
        problems.append(Problem(f"Неверная ссылка на склад в поле «{label}»", field=field))
        return None

    if kind in NEEDED_ROLES:
        if role in NEEDED_ROLES[kind] and key is None:
            problems.append(Problem(f"Укажите {label.lower()}", field=field))
        if role not in NEEDED_ROLES[kind] and key is not None:
            problems.append(Problem(
                f"При операции «{TYPE_NAMES[kind]}» поле «{label}» не заполняется", field=field
            ))
            return None

    if key is not None:
        warehouse = get_warehouse(conn, key)
        if warehouse is None:
            problems.append(Problem(f"{label} (ID {key}) не найден", field=field))
        return warehouse
    return None


def resolve_product(conn, raw_id, seen):
    try:
        key = parse_id(raw_id)
    except ValueError:
        return None, f'"{clean_text(raw_id)}"', "неверная ссылка на товар"
    if key is None:
        return None, None, "выберите товар"
    product = get_product(conn, key)
    if product is None:
        return None, f"ID {key}", "товар не найден"
    label = f"{product['sku']} ({product['name']})"
    if key in seen:
        return None, label, "товар уже указан в другой строке. Добавьте каждый товар только один раз"
    seen.add(key)
    return product, label, None


def stock_error(conn, product, quantity, source, destination):
    unit = product["unit_of_measure"]
    if source is not None:
        available = get_balance(conn, source["id"], product["id"])
        if available < quantity:
            return (
                f"недостаточно товара на складе {source['code']}: "
                f"доступно {format_quantity(available)} {unit}, "
                f"запрошено {format_quantity(quantity)} {unit}"
            )
    if destination is not None:
        available = get_balance(conn, destination["id"], product["id"])
        if available > MAX_QUANTITY_MILLI - quantity:
            return (
                f"остаток на складе {destination['code']} превысит "
                f"{format_quantity(MAX_QUANTITY_MILLI)} {unit}"
            )
    return None


def validate_lines(conn, lines, source, destination, problems):
    if not lines:
        problems.append(Problem("Документ должен содержать хотя бы одну позицию", field="lines"))
    result, seen = [], set()
    for number, (raw_id, raw_quantity) in enumerate(lines, start=1):
        product, label, product_error = resolve_product(conn, raw_id, seen)
        if product_error:
            problems.append(Problem(product_error, line=number, product=label))
        try:
            quantity = parse_quantity(raw_quantity)
        except ValueError as error:
            problems.append(Problem(str(error), line=number, product=label))
            continue
        if product is None:
            continue
        error = stock_error(conn, product, quantity, source, destination)
        if error:
            problems.append(Problem(error, line=number, product=label))
        else:
            result.append(StockLine(product["id"], label, quantity))
    return result


def apply_stock(conn, lines, source, destination):
    if source is not None:
        for line in lines:
            updated = conn.execute("""
                UPDATE stock_balances
                SET quantity_milli = quantity_milli - :amount
                WHERE warehouse_id = :store AND product_id = :product
                  AND quantity_milli >= :amount
            """, {"amount": line.quantity, "store": source["id"], "product": line.product_id})
            if updated.rowcount != 1:
                raise ValidationError([Problem(
                    f"недостаточно товара на складе {source['code']}", product=line.label,
                )])
    if destination is not None:
        conn.executemany("""
            INSERT INTO stock_balances (warehouse_id, product_id, quantity_milli)
            VALUES (?, ?, ?)
            ON CONFLICT (warehouse_id, product_id) DO UPDATE
                SET quantity_milli = quantity_milli + excluded.quantity_milli
        """, ((destination["id"], line.product_id, line.quantity) for line in lines))


def post_movement(conn, movement_type, lines, source_warehouse_id=None,
                  destination_warehouse_id=None, note=None, *, document_id=None, posted_at=None):
    kind = clean_text(movement_type)
    problems = []
    if not kind:
        problems.append(Problem("Укажите вид операции", field="type"))
    elif kind not in TYPE_NAMES:
        problems.append(Problem(f"Недопустимый вид операции «{kind}»", field="type"))

    raw_lines = tuple(lines) if lines is not None else ()
    with write_transaction(conn):
        source = resolve_warehouse(conn, "source", source_warehouse_id, kind, problems)
        target = resolve_warehouse(conn, "destination", destination_warehouse_id, kind, problems)
        if source is not None and target is not None and source["id"] == target["id"]:
            problems.append(Problem("Склады отправителя и получателя должны различаться",
                                    field="destination_warehouse_id"))
        checked = validate_lines(conn, raw_lines, source, target, problems)
        if problems:
            raise ValidationError(problems)

        stamp = posted_at or datetime.now(timezone.utc).strftime(STAMP_FORMAT)
        header = conn.execute("""
            INSERT INTO movements (id, type, posted_at, source_warehouse_id,
                                   destination_warehouse_id, note)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (document_id, kind, stamp, source["id"] if source else None,
              target["id"] if target else None, clean_text(note) or None))
        movement_id = header.lastrowid
        conn.executemany("""
            INSERT INTO movement_lines (movement_id, product_id, quantity_milli)
            VALUES (?, ?, ?)
        """, ((movement_id, line.product_id, line.quantity) for line in checked))
        apply_stock(conn, checked, source, target)
        return movement_id
