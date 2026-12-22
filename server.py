"""Serve the review page and run local OCR."""

from __future__ import annotations

import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from ocr_logbook import DRAFT_PATH, get_progress, run_ocr, save_page_image, uploaded_pages

ROOT = Path(__file__).resolve().parent


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > 25 * 1024 * 1024:
            raise ValueError("Each photo must be 25 MB or smaller.")
        return self.rfile.read(length) if length else b""

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/pages":
            try:
                self._json(uploaded_pages())
            except Exception as error:
                self._json({"error": str(error)}, 400)
            return
        if path == "/api/draft":
            if DRAFT_PATH.exists():
                self._json(json.loads(DRAFT_PATH.read_text(encoding="utf-8")))
            else:
                self._json({"source": "none", "flights": [], "aircraft": [], "raw": {"left": [], "right": []}})
            return
        if path == "/api/ocr-progress":
            self._json(get_progress())
            return
        if path == "/api/ocr":
            try:
                self._json(run_ocr())
            except Exception as error:
                self._json({"error": str(error)}, 500)
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path in {"/api/pages/left", "/api/pages/right"}:
            side = path.rsplit("/", 1)[-1]
            try:
                saved = save_page_image(side, self._read_body(), self.headers.get("Content-Type") or "")
                payload = uploaded_pages()
                payload["saved"] = saved.name
                self._json(payload)
            except Exception as error:
                self._json({"error": str(error)}, 400)
            return
        self._json({"error": "Not found."}, 404)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
