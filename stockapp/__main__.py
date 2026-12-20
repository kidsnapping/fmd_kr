import argparse
import os
from pathlib import Path
from wsgiref.simple_server import make_server

from .web import App, ThreadingWSGIServer


def main(argv=None):
    parser = argparse.ArgumentParser(description="Учёт складских перемещений")
    parser.add_argument("--db", type=Path, default=os.environ.get("STOCKAPP_DB", "stock.db"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    options = parser.parse_args(argv)
    application = App(options.db)
    with make_server(options.host, options.port, application,
                     server_class=ThreadingWSGIServer) as server:
        print(f"Сервер запущен по адресу http://{options.host}:{server.server_port}/ "
              f"(база данных: {options.db.resolve()})", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
