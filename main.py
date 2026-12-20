import argparse
from contextlib import closing
from datetime import datetime, timedelta
import json
from pathlib import Path
import platform
import sqlite3
from statistics import median
from time import perf_counter_ns

from analytics import analytics
from import_data import export, load, write_json
from stockapp import db
from stockapp.domain import STAMP_FORMAT

ROOT = Path(__file__).resolve().parent
QUERIES = [
    statement.strip()
    for statement in (ROOT / "queries.sql").read_text(encoding="utf-8").split(";")
    if statement.strip()
]
VALUES = dict(
    kind="transfer", start="2026-03-01", stop="2026-04-01", prefix="B%", number=2,
    code="B", minimum=3000, new_code="TEST", new_name="Пробный", renamed="Резервный",
)


def operations(conn):
    results = {}
    conn.execute("SAVEPOINT demo")
    try:
        for index, sql in enumerate(QUERIES, start=1):
            cursor = conn.execute(sql, VALUES)
            results[str(index)] = [dict(row) for row in cursor] if cursor.description else cursor.rowcount
    finally:
        conn.execute("ROLLBACK TO demo")
        conn.execute("RELEASE demo")
    return results


def benchmark_rows(total):
    first = datetime(2026, 3, 1)
    for position in range(total):
        transfer = position % 100 == 0
        stamp = (first + timedelta(minutes=position)).strftime(STAMP_FORMAT)
        yield ("transfer" if transfer else "receipt", stamp, 1 if transfer else None, 2)


def measure(conn, sql, parameters):
    plan = [row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql, parameters)]
    reference = conn.execute(sql, parameters).fetchall()
    durations = []
    for _ in range(7):
        start = perf_counter_ns()
        rows = conn.execute(sql, parameters).fetchall()
        durations.append((perf_counter_ns() - start) / 1_000_000)
        if rows != reference:
            raise ValueError("Нарушен состав или порядок результата")
    return {"plan": plan, "ms": durations, "median_ms": median(durations)}, reference


def benchmark():
    total = 20_000
    params = {name: VALUES[name] for name in ("kind", "start", "stop")}
    with closing(db.connect(":memory:")) as conn:
        conn.executescript(db.SCHEMA)
        with db.write_transaction(conn):
            conn.executemany("INSERT INTO warehouses VALUES (?, ?, ?)",
                             [(1, "A", "Центр"), (2, "B", "Север")])
            conn.executemany("""
                INSERT INTO movements (type, posted_at, source_warehouse_id, destination_warehouse_id)
                VALUES (?, ?, ?, ?)
            """, benchmark_rows(total))
        before, original = measure(conn, QUERIES[0], params)
        conn.execute("CREATE INDEX ix_kind_date ON movements (type, posted_at)")
        after, indexed = measure(conn, QUERIES[0], params)
        if original != indexed:
            raise ValueError("Индекс изменил результат запроса")
    return dict(python=platform.python_version(), sqlite=sqlite3.sqlite_version, rows=total,
                parameters=params, before=before, after=after, matches=len(original), equal=True)


def main(argv=None):
    handlers = {"queries": operations, "analytics": analytics}
    parser = argparse.ArgumentParser(description="Складские перемещения")
    parser.add_argument("command", choices=("load", *handlers, "export", "index"))
    parser.add_argument("--small", action="store_true", help="использовать контрольный набор")
    options = parser.parse_args(argv)
    dataset = "small" if options.small else "main"
    command = options.command
    directory = ROOT / "results"
    directory.mkdir(exist_ok=True)
    if command == "index":
        result, output = benchmark(), directory / "index.json"
    else:
        output = directory / f"{dataset}_{command}.json"
        path = ROOT / f"{dataset}.db"
        if command == "load":
            db.init_db(path)
        elif not path.exists():
            parser.error("Сначала выполните загрузку соответствующего набора командой load")
        with closing(db.connect(path)) as conn:
            if command == "export":
                result = export(conn, output)
                print(output.name, "Документов:", len(result["movements"]), "Обратное чтение выполнено.")
                return
            result = load(conn, ROOT / "data" / dataset) if command == "load" else handlers[command](conn)

    write_json(output, result)
    print(output.name, json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
