"""HTTP server for the playground (standard library only).

Privacy and safety:
- Listens on 127.0.0.1 only, so other computers cannot reach it.
- Rejects requests from other websites open in the same browser (Host, Origin and
  content type checks).
- The page may load nothing from outside (Content-Security-Policy).
- Logs nothing about requests. Errors print the exception type only, because exception
  messages and tracebacks could contain report text.
"""

from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from autocomplete.model import ModelUnavailable
from core.types import ReportContext
from playground.service import Playground

STATIC_DIR = Path(__file__).with_name("static")
_STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
MAX_BODY = 1_000_000  # bytes

NOT_INSTALLED = "Yapay zekâ modeli bu bilgisayarda kurulu değil. Kurulum adımları: src/README.md"
NOT_LOADED = "Beklenmeyen bir hata oluştu. Ayrıntı için terminale bakın."


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let two servers share one port without an error.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int, service: Playground):
        self.service = service
        super().__init__(("127.0.0.1", port), _Handler)

    def handle_error(self, request, client_address) -> None:
        error = sys.exc_info()[1]
        if not isinstance(error, ConnectionError):  # the browser gave up on a stale request
            _report(error)


def make_server(service: Playground, port: int) -> _Server:
    return _Server(port, service)


def _report(error: BaseException | None) -> None:
    print(f"playground: {type(error).__name__}", file=sys.stderr)


class _Refused(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep the connection open between keystrokes
    disable_nagle_algorithm = True
    server: _Server

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_GET(self) -> None:
        self._answer(self._get)

    def do_POST(self) -> None:
        self._answer(self._post)

    def _answer(self, action) -> None:
        # Read the request before refusing it: closing early can drop the answer on Windows.
        length = self.headers.get("Content-Length", "0")
        self._size = int(length) if length.isascii() and length.isdigit() else MAX_BODY + 1
        self._raw = self.rfile.read(self._size) if self._size <= MAX_BODY else b""
        try:
            self._check_origin()
            status, body, content_type = 200, *action()
        except _Refused as e:
            status, body, content_type = e.status, *_json({"error": e.message})
        except ModelUnavailable:
            status, body, content_type = 503, *_json({"error": NOT_INSTALLED})
        except Exception as e:
            _report(e)
            status, body, content_type = 500, *_json({"error": NOT_LOADED})
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", _POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        if status != 200:  # an oversized request body was not read
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _check_origin(self) -> None:
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in hosts or (
            origin is not None and origin not in {f"http://{h}" for h in hosts}
        ):
            raise _Refused(403, "forbidden")

    def _get(self) -> tuple[bytes, str]:
        if self.path == "/api/setup":
            return _json(self.server.service.setup())
        if self.path not in _STATIC:
            raise _Refused(404, "not found")
        name, content_type = _STATIC[self.path]
        return (STATIC_DIR / name).read_bytes(), content_type

    def _post(self) -> tuple[bytes, str]:
        data = self._body()
        service = self.server.service
        match self.path:
            case "/api/suggest":
                text, context = _report_input(data)
                try:
                    return _json(service.suggest(text, _field(data, "cursor", int), context))
                except ValueError:
                    raise _Refused(400, "bad cursor") from None
            case "/api/lint":
                return _json(service.lint(*_report_input(data)))
            case "/api/semantic":
                return _json(service.semantic(*_report_input(data)))
            case "/api/semantic/cancel":
                return _json(service.cancel_semantic())
            case "/api/model":
                return _json(service.set_model(_field(data, "enabled", bool)))
            case "/api/mode":
                try:
                    return _json(service.set_mode(_field(data, "mode", str)))
                except ValueError:
                    raise _Refused(400, "unknown mode") from None
            case "/api/usage/accepted":
                try:
                    return _json(service.accepted(_field(data, "source", str)))
                except ValueError:
                    raise _Refused(400, "unknown source") from None
            case "/api/usage/finish":
                return _json(service.finish_report(*_report_input(data)))
        raise _Refused(404, "not found")

    def _body(self) -> dict[str, Any]:
        # A JSON content type makes browsers ask permission first for cross-site requests.
        if self.headers.get_content_type() != "application/json":
            raise _Refused(415, "expected application/json")
        if self._size > MAX_BODY:
            raise _Refused(413, "report too long")
        try:
            data = json.loads(self._raw)
        except ValueError:
            raise _Refused(400, "invalid JSON") from None
        if not isinstance(data, dict):
            raise _Refused(400, "expected an object")
        return data


def _json(data: dict[str, Any]) -> tuple[bytes, str]:
    return json.dumps(data).encode("ascii"), "application/json"


def _field(data: dict[str, Any], name: str, kind: type) -> Any:
    value = data.get(name)
    if type(value) is not kind:
        raise _Refused(400, f"bad field: {name}")
    return value


def _report_input(data: dict[str, Any]) -> tuple[str, ReportContext]:
    text = _field(data, "text", str)
    raw = _field(data, "context", dict)
    values = {name: raw.get(name) or None for name in ("patient_sex", "modality", "body_part")}
    if values["patient_sex"] not in ("F", "M", None) or not all(
        value is None or isinstance(value, str) for value in values.values()
    ):
        raise _Refused(400, "bad field: context")
    return text, ReportContext(**values)
