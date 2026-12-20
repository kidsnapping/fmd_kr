"""Common values and validation errors for warehouse operations."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import re

RECEIPT = "receipt"
ISSUE = "issue"
TRANSFER = "transfer"
TYPE_NAMES = {RECEIPT: "Приход", ISSUE: "Расход", TRANSFER: "Перемещение"}
MOVEMENT_TYPES = tuple(TYPE_NAMES)
NEEDED_ROLES = {
    RECEIPT: frozenset({"destination"}),
    ISSUE: frozenset({"source"}),
    TRANSFER: frozenset({"source", "destination"}),
}
SCALE = 1_000
MAX_QUANTITY_MILLI = 999_999_999_999_999
STAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
NUMBER = re.compile(r"[+-]?(?:[0-9]+[.]?[0-9]*|[.][0-9]+)")


@dataclass(frozen=True)
class Problem:
    message: str
    field: str | None = None
    line: int | None = None
    product: str | None = None

    def __str__(self):
        context = []
        if self.line is not None:
            context.append(f"Строка {self.line}")
        if self.product is not None:
            context.append(f"товар {self.product}")
        return f"{', '.join(context)}: {self.message}" if context else self.message


class ValidationError(Exception):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(map(str, self.problems)))


class NotFoundError(Exception):
    pass


def clean_text(value):
    return "" if value is None else str(value).strip()


def parse_quantity(value):
    text = format(value, "f") if isinstance(value, Decimal) else clean_text(value)
    if not text:
        raise ValueError("укажите количество")
    if not NUMBER.fullmatch(text):
        raise ValueError(f"«{text}» — некорректное число")
    whole, _, tail = text.lstrip("+-").partition(".")
    whole = whole.lstrip("0")
    tail = tail.rstrip("0")
    if text.startswith("-") or not (whole or tail):
        raise ValueError("количество должно быть больше нуля")
    if len(tail) > 3:
        raise ValueError("допустимо не более трёх знаков после запятой")
    if len(whole) > 12:
        raise ValueError(f"количество не должно превышать {format_quantity(MAX_QUANTITY_MILLI)}")
    return SCALE * int(whole or "0") + int(tail.ljust(3, "0"))


def format_quantity(milli):
    whole, tail = divmod(abs(milli), SCALE)
    number = f"{whole}.{tail:03d}".rstrip("0").rstrip(".")
    return f"-{number}" if milli < 0 else number


def format_timestamp(stored):
    return datetime.strptime(stored, STAMP_FORMAT).strftime("%Y-%m-%d %H:%M:%S UTC")


def parse_id(value):
    if type(value) is int and 0 <= value <= 2**63 - 1:
        return value
    text = clean_text(value)
    if not text:
        return None
    if text.isascii() and text.isdecimal() and len(text) <= 18:
        return int(text)
    raise ValueError("неверный идентификатор")
