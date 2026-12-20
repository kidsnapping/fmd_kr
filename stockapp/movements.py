"""Posting form, balance inquiry and history screens."""
from itertools import zip_longest

from . import inventory
from .domain import MOVEMENT_TYPES, format_quantity, format_timestamp, parse_id
from .http import HTTPError, Response, redirect
from .views import (
    esc, options_html, page, problems_html, product_options, query_date,
    query_id, table, warehouse_cell, warehouse_options,
)


def quantity_ru(amount):
    return format_quantity(amount).replace(".", ",")


def line_row(products, product_id: str, quantity: str) -> str:
    return (
        "<tr>"
        '<td class="line-no"></td>'
        '<td class="line-product"><span class="mobile-label" aria-hidden="true">Товар</span>'
        '<select name="product_id" aria-label="Товар">'
        f'{options_html(products, product_id, blank="— выберите товар —")}</select></td>'
        '<td class="line-amount"><span class="mobile-label" aria-hidden="true">Количество</span>'
        f'<input name="quantity" value="{esc(quantity)}" inputmode="decimal"'
        ' autocomplete="off" size="14" aria-label="Количество" class="num"></td>'
        '<td class="line-action"><button type="button" class="remove-line js-only">Удалить</button></td>'
        "</tr>"
    )


def movement_form(conn, values: dict, problems=(), posted_id=None, status=200) -> Response:
    products = product_options(conn)
    warehouses = warehouse_options(conn)
    types = [(t, inventory.TYPE_NAMES[t]) for t in MOVEMENT_TYPES]
    lines = values.get("lines") or [("", "")]
    rows = "".join(line_row(products, product, quantity) for product, quantity in lines)

    banner = ""
    if posted_id is not None:
        banner = (f'<div class="success" role="status">Документ '
                  f'<a href="/movements/{posted_id}"><strong>#{posted_id}</strong></a>'
                  " проведён.</div>")
    setup = ""
    if not products or not warehouses:
        setup = ('<p class="muted">Сначала добавьте <a href="/products/new">товар</a>'
                 ' и <a href="/warehouses/new">склад</a>.</p>')

    content = f"""
<h1>Новый документ</h1>
{banner}
{problems_html(problems, "Документ отклонён. Остатки не изменились.")}
{setup}
<form method="post" action="/movements/new" id="movement-form" class="stack wide">
  <div class="row">
    <label>Вид операции
      <select name="type" id="movement-type" required>
        {options_html(types, values.get("type", ""), blank="— выберите вид —")}
      </select>
    </label>
    <label id="source-field">Склад-отправитель
      <select name="source_warehouse_id">
        {options_html(warehouses, values.get("source_warehouse_id", ""), blank="— не выбран —")}
      </select>
    </label>
    <label id="destination-field">Склад-получатель
      <select name="destination_warehouse_id">
        {options_html(warehouses, values.get("destination_warehouse_id", ""), blank="— не выбран —")}
      </select>
    </label>
  </div>
  <p class="muted">Для прихода выберите склад-получатель, для расхода — склад-отправитель.
    Для перемещения укажите два разных склада.</p>
  <fieldset>
    <legend>Позиции</legend>
    <div class="table-wrap line-wrap"><table class="lines">
      <thead><tr><th scope="col">№</th><th scope="col">Товар</th><th scope="col">Количество</th><th scope="col"></th></tr></thead>
      <tbody id="lines">{rows}</tbody>
    </table></div>
    <template id="line-template">{line_row(products, "", "")}</template>
    <p>
      <button type="button" id="add-line" class="js-only">Добавить строку</button>
      <noscript><button type="submit" name="action" value="add_line" formnovalidate>Добавить строку</button></noscript>
    </p>
    <p class="muted">Добавьте каждый товар один раз. Введите положительное количество с точностью до тысячных, например 1,25.
      Пустые строки пропускаются.</p>
  </fieldset>
  <label>Примечание (необязательно)
    <textarea name="note" rows="2">{esc(values.get("note", ""))}</textarea>
  </label>
  <div><button type="submit" name="action" value="post" class="primary">Провести документ</button></div>
</form>
<script src="/assets/movement.js" defer></script>"""
    return page("Новый документ", content, "/movements/new", status)


def movement_screen(request, conn):
    if request.method == "GET":
        try:
            posted = parse_id(request.query.get("posted"))
        except ValueError:
            posted = None
        if posted is not None and inventory.get_movement(conn, posted) is None:
            posted = None
        return movement_form(conn, {}, posted_id=posted)

    form = request.form
    values = {key: form.get(key) for key in
              ("type", "source_warehouse_id", "destination_warehouse_id", "note")}
    lines = [
        (product, amount)
        for product, amount in zip_longest(form.getlist("product_id"),
                                           form.getlist("quantity"), fillvalue="")
        if product.strip() or amount.strip()
    ]
    values["lines"] = lines
    if form.get("action") == "add_line":
        values["lines"].append(("", ""))
        return movement_form(conn, values)
    try:
        number = inventory.post_movement(
            conn, values["type"],
            ((product, amount.replace(",", ".")) for product, amount in lines),
            values["source_warehouse_id"], values["destination_warehouse_id"], values["note"],
        )
    except inventory.ValidationError as error:
        return movement_form(conn, values, error.problems, status=422)
    return redirect(f"/movements/new?posted={number}")


def balances_index(request, conn):
    problems = []
    warehouse_id = query_id(request.query, "warehouse_id", "Склад", problems)
    product_id = query_id(request.query, "product_id", "Товар", problems)
    balances = [] if problems else inventory.list_balances(conn, warehouse_id, product_id)
    rows = [
        [esc(b["sku"]), esc(b["product_name"]),
         warehouse_cell(b["warehouse_code"], b["warehouse_name"]),
         quantity_ru(b["quantity_milli"]), esc(b["unit_of_measure"])]
        for b in balances
    ]
    content = f"""
<div class="page-header"><h1>Остатки</h1><a class="button primary" href="/movements/new">Новый документ</a></div>
{problems_html(problems, "Проверьте параметры отбора.")}
<form method="get" action="/balances" class="filters">
  <label>Склад
    <select name="warehouse_id">{options_html(warehouse_options(conn), request.query.get("warehouse_id"), blank="Все склады")}</select>
  </label>
  <label>Товар
    <select name="product_id">{options_html(product_options(conn), request.query.get("product_id"), blank="Все товары")}</select>
  </label>
  <div><button type="submit">Применить</button> <a href="/balances">Сбросить</a></div>
</form>
{table(["Артикул", "Товар", "Склад", "Количество", "Единица измерения"], rows, numeric={3}, empty="Данных об остатках нет.")}"""
    return page("Остатки", content, "/balances")


def movements_index(request, conn):
    query = request.query
    problems = []
    date_from = query_date(query, "date_from", "Начальная дата", problems)
    date_to = query_date(query, "date_to", "Конечная дата", problems)
    if date_from and date_to and date_from > date_to:
        problems.append("Начальная дата не может быть позже конечной.")
    movement_type = query.get("type").strip()
    if movement_type and movement_type not in MOVEMENT_TYPES:
        problems.append("Неверный вид операции.")
    product_id = query_id(query, "product_id", "Товар", problems)
    warehouse_id = query_id(query, "warehouse_id", "Склад", problems)

    movements = [] if problems else inventory.list_movements(
        conn,
        date_from=date_from,
        date_to=date_to,
        movement_type=movement_type or None,
        product_id=product_id,
        warehouse_id=warehouse_id,
    )
    rows = [
        [f'<a href="/movements/{m["id"]}">#{m["id"]}</a>',
         esc(format_timestamp(m["posted_at"])),
         esc(inventory.TYPE_NAMES[m["type"]]),
         warehouse_cell(m["source_code"], m["source_name"]),
         warehouse_cell(m["destination_code"], m["destination_name"]),
         str(m["line_count"]),
         esc(m["note"])]
        for m in movements
    ]
    types = [(t, inventory.TYPE_NAMES[t]) for t in MOVEMENT_TYPES]
    content = f"""
<div class="page-header"><h1>История операций</h1><a class="button primary" href="/movements/new">Новый документ</a></div>
{problems_html(problems, "Проверьте параметры отбора.")}
<form method="get" action="/movements" class="filters">
  <label>С даты (UTC)<input type="date" name="date_from" value="{esc(query.get("date_from"))}"></label>
  <label>По дату (UTC)<input type="date" name="date_to" value="{esc(query.get("date_to"))}"></label>
  <label>Вид операции
    <select name="type">{options_html(types, movement_type, blank="Все виды")}</select>
  </label>
  <label>Товар
    <select name="product_id">{options_html(product_options(conn), query.get("product_id"), blank="Все товары")}</select>
  </label>
  <label>Склад (отправитель или получатель)
    <select name="warehouse_id">{options_html(warehouse_options(conn), query.get("warehouse_id"), blank="Все склады")}</select>
  </label>
  <div><button type="submit">Применить</button> <a href="/movements">Сбросить</a></div>
</form>
{table(["№", "Дата проведения (UTC)", "Вид операции", "Отправитель", "Получатель", "Позиций", "Примечание"], rows, numeric={5}, empty="Документы не найдены.")}"""
    return page("История операций", content, "/movements")


def movement_show(request, conn, movement_id):
    detail = inventory.get_movement(conn, int(movement_id))
    if detail is None:
        raise HTTPError(404, "Документ не найден.")
    header, lines = detail
    rows = [
        [esc(line["sku"]), esc(line["name"]), quantity_ru(line["quantity_milli"]),
         esc(line["unit_of_measure"])]
        for line in lines
    ]
    note = esc(header["note"]) if header["note"] else '<span class="muted">—</span>'
    content = f"""
<h1>Документ #{header["id"]}</h1>
<dl class="header">
  <dt>Номер</dt><dd>{header["id"]}</dd>
  <dt>Вид операции</dt><dd>{esc(inventory.TYPE_NAMES[header["type"]])}</dd>
  <dt>Дата проведения</dt><dd>{esc(format_timestamp(header["posted_at"]))}</dd>
  <dt>Склад-отправитель</dt><dd>{warehouse_cell(header["source_code"], header["source_name"])}</dd>
  <dt>Склад-получатель</dt><dd>{warehouse_cell(header["destination_code"], header["destination_name"])}</dd>
  <dt>Примечание</dt><dd>{note}</dd>
</dl>
<h2>Позиции</h2>
{table(["Артикул", "Товар", "Количество", "Единица измерения"], rows, numeric={2})}
<p><a href="/movements">К истории операций</a></p>"""
    return page(f"Документ #{header['id']}", content, "/movements")
