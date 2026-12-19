"""End-to-end rendered capture against a local fixture site. Used by CI."""

from __future__ import annotations

import sys
import tempfile
import threading
from pathlib import Path

from sitegrab.config import Config
from sitegrab.grab import Grabber
from sitegrab.report import Log
from sitegrab.server import RangeHandler, ThreadingServer, free_port

PAGE = b"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>fixture</title>
<link rel="stylesheet" href="/style.css">
</head><body>
<h1 id="h">static</h1>
<img src="/pic.svg" alt="">
<div style="background-image:url('/pic.svg')"></div>
<script>
  document.getElementById('h').textContent = 'javascript ran';
  fetch('/data.json').then(r => r.json()).then(d => {
    document.body.setAttribute('data-value', d.value);
  });
  document.title = 'ready';
</script>
</body></html>
"""

ROUTES = {
    "/": (200, "text/html; charset=utf-8", PAGE),
    "/style.css": (200, "text/css", b"body{background:url('/pic.svg')}"),
    "/pic.svg": (200, "image/svg+xml", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
    "/data.json": (200, "application/json", b'{"value": 7}'),
    "/robots.txt": (200, "text/plain", b"User-agent: *\nAllow: /\n"),
}


class Fixture(RangeHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(Path.cwd()), **kwargs)

    def do_GET(self) -> None:
        route = ROUTES.get(self.path.split("?")[0])
        if not route:
            self.send_error(404)
            return
        status, content_type, body = route
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    port = free_port()
    httpd = ThreadingServer(("127.0.0.1", port), Fixture)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    out = Path(tempfile.mkdtemp(prefix="sitegrab-smoke-"))
    cfg = Config(start_url=f"http://127.0.0.1:{port}/", out_dir=out, mode="page", wait_ms=300)
    log = Log(quiet=True)
    problems = 0
    try:
        Grabber(cfg, log).run()
        page = out / "index.html"
        html = page.read_text("utf-8") if page.is_file() else ""
        checks = {
            "entry page saved": bool(html),
            "post-JS DOM": "javascript ran" in html,
            "stylesheet localised": 'href="style.css"' in html,
            "background localised": "url('pic.svg')" in html or 'url("pic.svg")' in html,
            "screenshot": (out / "_snapshot" / "screenshot.png").is_file(),
            "raw snapshot": any((out / "_snapshot" / "raw").glob("*.html")),
            "manifest": (out / "_report" / "manifest.json").is_file(),
        }
        for name, ok in checks.items():
            print(("ok    " if ok else "FAIL  ") + name)
            problems += 0 if ok else 1
    finally:
        httpd.shutdown()
        httpd.server_close()

    print(f"output: {out}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
