"""Serve the review page and run local OCR."""

from __future__ import annotations

import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ocr_logbook import DRAFT_PATH, PAGES_DIR, get_progress, ocr_drawn_region, page_image, page_layout, run_ocr

ROOT = Path(__file__).resolve().parent
TEMPLATE_PATH = ROOT / "templates" / "logbook_template_faa_1.csv"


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

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/pages":
            left = page_image("left")
            right = page_image("right")
            self._json({
                "left": f"pages/{left.name}" if left else "",
                "right": f"pages/{right.name}" if right else "",
                "pages": [f"pages/{image.name}" for image in (left, right) if image],
            })
            return
        if path == "/api/draft":
            if DRAFT_PATH.exists():
                draft = json.loads(DRAFT_PATH.read_text(encoding="utf-8"))
            else:
                draft = {"source": "none", "flights": [], "aircraft": [], "raw": {"left": [], "right": []}}
            try:
                draft["layout"] = page_layout()
            except Exception:
                draft.setdefault("layout", {"left": {"rows": []}})
            self._json(draft)
            return
        if path == "/api/ocr-progress":
            self._json(get_progress())
            return
        if path == "/api/template":
            if not TEMPLATE_PATH.exists():
                self._json({"error": "ForeFlight template is missing from templates/logbook_template_faa_1.csv."}, 404)
                return
            body = TEMPLATE_PATH.read_bytes()
            if not body.startswith(b"ForeFlight Logbook Import"):
                self._json({"error": "The ForeFlight template header is missing or changed."}, 500)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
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
        if path == "/api/ocr-region":
            length = int(self.headers.get("Content-Length", "0"))
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
                side = payload.get("side")
                if side not in {"left", "right"}:
                    raise ValueError("OCR side must be left or right.")
                points = payload.get("points") or []
                result = ocr_drawn_region(
                    side,
                    points,
                    str(payload.get("field") or ""),
                    bool(payload.get("lines")),
                )
                self._json(result)
            except Exception as error:
                self._json({"error": str(error)}, 400)
            return
        if path != "/api/upload":
            self._json({"error": "Unknown upload path."}, 404)
            return
        side = parse_qs(urlparse(self.path).query).get("side", [""])[0]
        if side not in {"left", "right"}:
            self._json({"error": "Upload side must be left or right."}, 400)
            return
        length = int(self.headers.get("Content-Length", "0"))
        data = self.rfile.read(length)
        if data.startswith(b"\xff\xd8\xff"):
            suffix = ".jpg"
        elif data.startswith(b"\x89PNG\r\n\x1a\n"):
            suffix = ".png"
        else:
            self._json({"error": "Upload a JPEG or PNG photo."}, 400)
            return
        PAGES_DIR.mkdir(exist_ok=True)
        for old in PAGES_DIR.glob(f"{side}.*"):
            old.unlink()
        dest = PAGES_DIR / f"{side}{suffix}"
        dest.write_bytes(data)
        self._json({"side": side, "path": f"pages/{dest.name}"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
