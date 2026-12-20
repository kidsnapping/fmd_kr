"""Small WSGI request adapter for URL-encoded forms."""
from dataclasses import dataclass
from http import HTTPStatus
from urllib.parse import parse_qs, urlsplit

MAX_BODY_BYTES = 1_000_000
MAX_FORM_FIELDS = 10_000


class HTTPError(Exception):
    def __init__(self, status, message, headers=()):
        super().__init__(message)
        self.status = status
        self.headers = headers


@dataclass(frozen=True)
class Params:
    data: dict

    def get(self, name):
        return self.data.get(name, [""])[0]

    def getlist(self, name):
        return self.data.get(name, ())


def parse_fields(raw):
    try:
        return Params(parse_qs(raw, keep_blank_values=True, max_num_fields=MAX_FORM_FIELDS))
    except ValueError as error:
        raise HTTPError(400, "Слишком много полей.") from error


def form_data(environ):
    try:
        length = int(environ.get("CONTENT_LENGTH") or "0")
    except ValueError:
        length = -1
    if length < 0:
        raise HTTPError(400, "Неверная длина запроса.")
    if length > MAX_BODY_BYTES:
        raise HTTPError(413, "Размер формы превышает допустимый.")
    body = environ["wsgi.input"].read(length) if length else b""
    return parse_fields(body.decode("latin-1"))


def require_same_origin(environ):
    fetch_site = environ.get("HTTP_SEC_FETCH_SITE")
    origin = environ.get("HTTP_ORIGIN")
    if fetch_site and fetch_site not in {"same-origin", "none"}:
        raise HTTPError(403, "Отправка формы с другого сайта запрещена.")
    if origin is not None:
        try:
            from_host = urlsplit(origin).netloc
        except ValueError:
            from_host = ""
        if not from_host or from_host != environ.get("HTTP_HOST"):
            raise HTTPError(403, "Отправка формы с другого сайта запрещена.")


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    query: Params
    form: Params

    @classmethod
    def from_environ(cls, environ):
        method = environ.get("REQUEST_METHOD", "GET").upper()
        if method == "POST":
            require_same_origin(environ)
        query = parse_fields(environ.get("QUERY_STRING", ""))
        form = form_data(environ) if method == "POST" else Params({})
        return cls(method, environ.get("PATH_INFO") or "/", query, form)


@dataclass(frozen=True)
class Response:
    body: str = ""
    status: int = 200
    headers: tuple = ()
    content_type: str = "text/html; charset=utf-8"

    def send(self, start_response):
        payload = self.body.encode("utf-8")
        headers = [
            ("Content-Type", self.content_type),
            ("Content-Length", str(len(payload))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "same-origin"),
            *self.headers,
        ]
        start_response(f"{self.status} {HTTPStatus(self.status).phrase}", headers)
        return [payload]


def redirect(path):
    return Response(status=303, headers=(("Location", path),))
