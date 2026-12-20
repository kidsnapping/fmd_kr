import csv
from datetime import datetime, timedelta
from pathlib import Path

from import_data import write_json

ROOT = Path(__file__).resolve().parent
CATALOG = {
    "B01": "Болт М8", "G01": "Гайка М8", "S01": "Шайба М8",
    "B02": "Болт М10", "G02": "Гайка М10", "S02": "Шайба М10",
    "V01": "Винт М4", "V02": "Винт М5", "D01": "Дюбель 6 мм",
    "D02": "Дюбель 8 мм", "K01": "Кронштейн", "P01": "Петля",
}


def sample_operations():
    yield "receipt", None, "A", [("B01", 10), ("G01", 5)], "Начальная поставка"
    yield "transfer", "A", "B", [("B01", 4), ("G01", 2)], None
    yield "issue", "B", None, [("B01", 3)], None


def main_operations():
    keys = list(CATALOG)
    yield "receipt", None, "A", [(sku, 200) for sku in keys], "Начальная поставка"
    for batch in range(60):
        store = ("B", "C")[batch % 2]
        sku = keys[(batch // 2) % len(keys)]
        cargo = [(sku, 2 + batch % 5)]
        if batch % 3 == 0 and sku != "B01":
            cargo.append(("B01", 2))
        yield "transfer", "A", store, cargo, None
        yield "issue", store, None, [(sku, 1 + batch % 2)], None
    yield "transfer", "B", "C", [("B01", 10)], "Пополнение южного склада"


def generate(small):
    folder = ROOT / "data" / ("small" if small else "main")
    folder.mkdir(parents=True, exist_ok=True)
    catalog = list(CATALOG.items())
    if small:
        catalog = catalog[:3]
    with (folder / "products.csv").open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(("article", "title", "unit"))
        writer.writerows((sku, title, "шт.") for sku, title in catalog)

    stores = {"A": "Центральный", "B": "Северный"}
    if not small:
        stores["C"] = "Южный"
    operations = list(sample_operations() if small else main_operations())
    operations.append(("transfer", "A", "B", [("X99", 1)], None))
    start = datetime(2026, 3, 1, 8)
    step = timedelta(hours=24 if small else 6)
    documents = [
        dict(number=index + 1, kind=kind, time=(start + step * index).isoformat() + "Z",
             source=sender, target=receiver, note=note,
             lines=[dict(article=sku, amount=str(amount)) for sku, amount in cargo])
        for index, (kind, sender, receiver, cargo, note) in enumerate(operations)
    ]
    write_json(folder / "stock.json", {"stores": stores, "documents": documents})


if __name__ == "__main__":
    generate(False)
    generate(True)
    print("Сформированы наборы data/main и data/small")
