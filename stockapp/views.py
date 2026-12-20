"""Shared page layout and small HTML components."""
from datetime import date
from html import escape

from . import inventory
from .domain import parse_id
from .http import Response

NAVIGATION = (
    ("/balances", "Остатки"),
    ("/movements", "История операций"),
    ("/movements/new", "Новый документ"),
    ("/products", "Товары"),
    ("/warehouses", "Склады"),
)


def esc(value):
    return escape("" if value is None else str(value))


def page(title, content, active=None, status=200, headers=()):
    links = []
    for path, label in NAVIGATION:
        flag = ' aria-current="page"' if path == active else ""
        links.append(f'<a href="{path}"{flag}>{esc(label)}</a>')
    html = f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)} · Складской учёт</title>
  <link rel="stylesheet" href="/assets/site.css">
</head>
<body>
  <aside class="sidebar">
    <a class="brand" href="/balances">Складской учёт</a>
    <nav aria-label="Разделы">{"".join(links)}</nav>
  </aside>
  <main id="content">{content}</main>
</body>
</html>"""
    return Response(html, status, headers)


def options_html(options, selected, blank=None):
    value = (selected or "").strip()
    entries = ([("", blank)] if blank is not None else []) + list(options)
    return "".join(
        f'<option value="{esc(key)}"{" selected" if str(key) == value and key != "" else ""}>'
        f'{esc(label)}</option>'
        for key, label in entries
    )


def table(headers, rows, numeric=(), empty="Нет данных."):
    if not rows:
        return f'<p class="empty">{esc(empty)}</p>'

    def row_markup(tag, cells):
        columns = []
        for index, content in enumerate(cells):
            scope = ' scope="col"' if tag == "th" else ""
            align = ' class="num"' if index in numeric else ""
            columns.append(f"<{tag}{scope}{align}>{content}</{tag}>")
        return "<tr>" + "".join(columns) + "</tr>"

    head = row_markup("th", map(esc, headers))
    records = "".join(row_markup("td", row) for row in rows)
    return f'<div class="table-wrap"><table><thead>{head}</thead><tbody>{records}</tbody></table></div>'


def problems_html(problems, heading):
    if not problems:
        return ""
    items = "".join(f"<li>{esc(problem)}</li>" for problem in problems)
    return f'<div class="error" role="alert"><strong>{esc(heading)}</strong><ul>{items}</ul></div>'


def query_id(params, name, label, problems):
    try:
        return parse_id(params.get(name))
    except ValueError:
        problems.append(f"Неверный фильтр «{label}».")
        return None


def query_date(params, name, label, problems):
    raw = params.get(name).strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        problems.append(f"{label} должна быть датой в формате ГГГГ-ММ-ДД.")
        return None


def warehouse_options(conn):
    return [(row["id"], f"{row['code']} — {row['name']}") for row in inventory.list_warehouses(conn)]


def product_options(conn):
    return [(row["id"], f"{row['sku']} — {row['name']} ({row['unit_of_measure']})")
            for row in inventory.list_products(conn)]


def warehouse_cell(code, name):
    return esc(f"{code} — {name}") if code is not None else '<span class="muted">—</span>'
