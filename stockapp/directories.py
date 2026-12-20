"""Shared catalog screens for products and warehouses."""
from dataclasses import dataclass

from . import inventory
from .http import HTTPError, redirect
from .views import esc, page, problems_html, table


@dataclass(frozen=True)
class DirectoryPage:
    base: str
    title: str
    new_title: str
    edit_title: str
    missing: str
    columns: tuple
    fetch: object
    create: object
    update: object

    def index(self, request, conn):
        search_box = ""
        if self.base == "/products":
            term = request.query.get("q").strip()
            data = inventory.list_products(conn, term)
            clear = '<a href="/products">Сбросить</a>' if term else ""
            search_box = f"""
            <form class="filters" role="search">
              <label>Поиск по артикулу или названию
                <input type="search" name="q" value="{esc(term)}">
              </label>
              <button>Найти</button>{clear}
            </form>"""
            empty = f'Нет товаров по запросу "{term}".' if term else "Товары пока не добавлены."
        else:
            data = inventory.list_warehouses(conn)
            empty = "Склады пока не добавлены."

        rows = [
            [*(esc(row[key]) for key, _ in self.columns),
             f'<a href="{self.base}/{row["id"]}/edit">Изменить</a>']
            for row in data
        ]
        headers = [label for _, label in self.columns] + [""]
        content = f"""
        <div class="page-header">
          <h1>{self.title}</h1>
          <a class="button primary" href="{self.base}/new">{self.new_title}</a>
        </div>
        {search_box}
        {table(headers, rows, empty=empty)}
        """
        return page(self.title, content, self.base)

    def form(self, request, conn, raw_id=None):
        record_id = int(raw_id) if raw_id is not None else None
        values = {}
        action = f"{self.base}/new"
        title = self.new_title
        if record_id is not None:
            current = self.fetch(conn, record_id)
            if current is None:
                raise HTTPError(404, self.missing)
            values = dict(current)
            title = f"{self.edit_title} {current[self.columns[0][0]]}"
            action = f"{self.base}/{record_id}/edit"

        problems = ()
        if request.method == "POST":
            values = {key: request.form.get(key) for key, _ in self.columns}
            try:
                if record_id is None:
                    self.create(conn, **values)
                else:
                    self.update(conn, record_id, **values)
            except inventory.ValidationError as error:
                problems = error.problems
            except inventory.NotFoundError as error:
                raise HTTPError(404, self.missing) from error
            else:
                return redirect(self.base)

        controls = "".join(
            f'<label>{label}<input name="{key}" value="{esc(values.get(key))}" required></label>'
            for key, label in self.columns
        )
        content = f"""
        <h1>{esc(title)}</h1>
        {problems_html(problems, "Данные не сохранены. Исправьте ошибки.")}
        <form class="stack form-card" method="post" action="{action}">
          {controls}
          <div class="actions"><button class="primary">Сохранить</button>
          <a href="{self.base}">Отмена</a></div>
        </form>
        """
        return page(title, content, self.base, 422 if problems else 200)


PRODUCTS = DirectoryPage(
    "/products", "Товары", "Новый товар", "Изменить товар", "Товар не найден.",
    (("sku", "Артикул"), ("name", "Название"), ("unit_of_measure", "Единица измерения")),
    inventory.get_product, inventory.create_product, inventory.update_product,
)
WAREHOUSES = DirectoryPage(
    "/warehouses", "Склады", "Новый склад", "Изменить склад", "Склад не найден.",
    (("code", "Код"), ("name", "Название")),
    inventory.get_warehouse, inventory.create_warehouse, inventory.update_warehouse,
)
