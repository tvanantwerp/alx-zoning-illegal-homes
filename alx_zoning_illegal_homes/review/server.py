"""The ``review`` command: serve a review's page on this computer and save each answer.

The server listens only on 127.0.0.1. It serves the page's own files, the
review's list and its answers, and writes an answer to the review's
`answers.json` as soon as the page sends it.
"""
import argparse
import json
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .answers import load_answers, save_answer
from .build import REVIEWS_DIR

PAGE_DIR = Path(__file__).with_name("page")
CONTENT_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
                 ".json": "application/json"}


def make_server(folder: Path, port: int = 0) -> ThreadingHTTPServer:
    """A server for the review kept in `folder`. Port 0 lets the system pick a free one."""
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            """Keep the terminal quiet. Errors still reach the page."""

        def _send(self, status, body: bytes, content_type="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, value):
            self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"))

        def do_GET(self):
            path = unquote(urlsplit(self.path).path)
            if path == "/":
                path = "/page/index.html"
            if path == "/api/list":
                self._send(HTTPStatus.OK, (folder / "items.json").read_bytes())
            elif path == "/api/answers":
                self._json(HTTPStatus.OK, load_answers(folder / "answers.json"))
            elif path.startswith("/api/points/") and _points_file(folder, path[len("/api/points/"):]):
                self._send(HTTPStatus.OK, (folder / "points" / path[len("/api/points/"):]).read_bytes())
            elif path.startswith("/page/") and _page_file(path[len("/page/"):]):
                file = PAGE_DIR / path[len("/page/"):]
                self._send(HTTPStatus.OK, file.read_bytes(),
                           CONTENT_TYPES.get(file.suffix, "application/octet-stream"))
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "There is nothing here."})

        def do_POST(self):
            if urlsplit(self.path).path != "/api/answers":
                self._json(HTTPStatus.NOT_FOUND, {"error": "There is nothing here."})
                return
            # Another web page open in the browser could post here too. Only the
            # review page itself may.
            origin = self.headers.get("Origin")
            if origin is not None and origin != f"http://127.0.0.1:{self.server.server_port}":
                self._json(HTTPStatus.FORBIDDEN, {"error": "Only the review page may save answers."})
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                if not isinstance(body, dict):
                    raise ValueError("An answer is sent as a JSON object.")
                review = json.loads((folder / "items.json").read_text(encoding="utf-8"))
                # An answer is stamped with the list's values, so it must be to
                # those values, not to ones a page loaded before a rebuild showed.
                listed = {item["id"]: item["values"] for item in review["items"]}
                if "values" in body and body["values"] != listed.get(body.get("id")):
                    self._json(HTTPStatus.CONFLICT, {"error": "The list was rebuilt after this "
                                                              "page loaded. Reload the page."})
                    return
                with lock:
                    saved = save_answer(folder / "answers.json", review, body.get("id"),
                                        body.get("answer"), body.get("note") or "")
            except (ValueError, AttributeError) as error:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return
            self._json(HTTPStatus.OK, {"id": body["id"], "saved": saved})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def _page_file(name: str) -> bool:
    """Whether `name` is exactly the path of one of the page's own files, such as
    "review.js" or "vendor/three.core.js"."""
    return name in {file.relative_to(PAGE_DIR).as_posix()
                    for file in PAGE_DIR.rglob("*") if file.is_file()}


def _points_file(folder: Path, name: str) -> bool:
    """Whether `name` is exactly one of the review's points files."""
    points = folder / "points"
    return points.is_dir() and name in {file.name for file in points.iterdir() if file.is_file()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="the review's folder in reviews/, such as heights")
    parser.add_argument("--port", type=int, default=0, help="default: any free port")
    parser.add_argument("--no-open", action="store_true", help="don't open a browser")
    args = parser.parse_args()
    folder = REVIEWS_DIR / args.name
    if not (folder / "items.json").exists():
        print(f"There is no list for {args.name!r} yet. "
              f"Run `uv run build-review {args.name}` first.")
        sys.exit(1)
    title = json.loads((folder / "items.json").read_text(encoding="utf-8"))["title"]
    server = make_server(folder, args.port)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Reviewing {title} at {url} — press Ctrl+C to stop")
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped. Your answers are saved.")
    finally:
        server.server_close()
