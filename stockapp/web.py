"""Routes from WSGI to the inventory screens."""
from contextlib import closing
from pathlib import Path
import re
from socketserver import ThreadingMixIn
import sys
import traceback
from wsgiref.simple_server import WSGIServer

from . import db, movements
from .directories import PRODUCTS, WAREHOUSES
from .http import HTTPError, Request, Response, redirect
from .views import esc, page

FILES = Path(__file__).with_name("assets")
ASSETS = {
    "/assets/site.css": ("site.css", "text/css; charset=utf-8"),
    "/assets/movement.js": ("movement.js", "text/javascript; charset=utf-8"),
}
ROUTES = tuple(
    (re.compile(pattern), methods, handler)
    for pattern, methods, handler in (
        (r"/products", ("GET",), PRODUCTS.index),
        (r"/products/new", ("GET", "POST"), PRODUCTS.form),
        (r"/products/([0-9]{1,18})/edit", ("GET", "POST"), PRODUCTS.form),
        (r"/warehouses", ("GET",), WAREHOUSES.index),
        (r"/warehouses/new", ("GET", "POST"), WAREHOUSES.form),
        (r"/warehouses/([0-9]{1,18})/edit", ("GET", "POST"), WAREHOUSES.form),
        (r"/movements/new", ("GET", "POST"), movements.movement_screen),
        (r"/movements", ("GET",), movements.movements_index),
        (r"/movements/([0-9]{1,18})", ("GET",), movements.movement_show),
        (r"/balances", ("GET",), movements.balances_index),
    )
)


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class App:
    def __init__(self, db_path):
        self.db_path = db_path
        db.init_db(db_path)

    def dispatch(self, request):
        if request.path == "/" and request.method == "GET":
            return redirect("/balances")
        if request.path in ASSETS and request.method == "GET":
            name, media_type = ASSETS[request.path]
            return Response((FILES / name).read_text(encoding="utf-8"), content_type=media_type)
        for pattern, methods, handler in ROUTES:
            match = pattern.fullmatch(request.path)
            if match:
                if request.method not in methods:
                    raise HTTPError(405, "Метод запроса не поддерживается.",
                                    (("Allow", ", ".join(methods)),))
                with closing(db.connect(self.db_path)) as conn:
                    return handler(request, conn, *match.groups())
        if request.path == "/" or request.path in ASSETS:
            raise HTTPError(405, "Метод запроса не поддерживается.", (("Allow", "GET"),))
        raise HTTPError(404, "Страница не найдена.")

    def __call__(self, environ, start_response):
        try:
            response = self.dispatch(Request.from_environ(environ))
        except HTTPError as error:
            title = f"Ошибка {error.status}"
            response = page(title, f"<h1>{title}</h1><p>{esc(error)}</p>",
                            status=error.status, headers=error.headers)
        except Exception:
            traceback.print_exc(file=environ.get("wsgi.errors", sys.stderr))
            response = page("Внутренняя ошибка", "<h1>Не удалось выполнить запрос</h1>", status=500)
        return response.send(start_response)
