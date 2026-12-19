"""Whole-pipeline checks without a browser: crawl, rewrite, verify."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from sitegrab.config import Config
from sitegrab.grab import Grabber, classify
from sitegrab.packaging import verify
from sitegrab.report import Log
from sitegrab.server import RangeHandler, ThreadingServer, free_port


def site() -> dict[str, tuple[int, str, bytes]]:
    return {
        "/": (200, "text/html", b'<a href="/a.html">a</a><a href="/b/">b</a>'
                               b'<img src="/i.png"><link rel=stylesheet href="/s.css">'),
        "/a.html": (200, "text/html", b'<a href="/">home</a><img src="/deep.png">'),
        "/b/": (200, "text/html", b'<a href="/a.html">a</a>'),
        "/s.css": (200, "text/css", b"body{background:url(/i.png)}"),
        "/i.png": (200, "image/png", b"\x89PNG\r\n\x1a\n" + b"0" * 32),
        "/deep.png": (200, "image/png", b"\x89PNG\r\n\x1a\n" + b"1" * 32),
        "/robots.txt": (200, "text/plain", b"User-agent: *\nAllow: /\n"),
    }


@pytest.fixture()
def server():
    routes = site()

    class Handler(RangeHandler):
        def do_GET(self) -> None:
            route = routes.get(self.path.split("?")[0])
            if not route:
                self.send_error(404)
                return
            status, content_type, body = route
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    port = free_port()
    httpd = ThreadingServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}/"
    httpd.shutdown()
    httpd.server_close()


def test_static_crawl_rewrites_and_verifies(server, tmp_path):
    cfg = Config(start_url=server, out_dir=tmp_path / "out", mode="site", depth=1, max_pages=10)
    log = Log(quiet=True)
    Grabber(cfg, log).run()

    index = (tmp_path / "out" / "index.html").read_text("utf-8")
    assert 'href="a.html"' in index
    assert 'href="b/index.html"' in index or 'href="b/"' in index
    assert 'src="i.png"' in index
    assert "http://127.0.0.1" not in index
    assert (tmp_path / "out" / "a.html").is_file()
    assert (tmp_path / "out" / "b" / "index.html").is_file()

    css = (tmp_path / "out" / "s.css").read_text("utf-8")
    assert "url(i.png)" in css

    manifest = (tmp_path / "out" / "_report" / "manifest.json").read_text("utf-8")
    assert '"pages"' in manifest
    assert (tmp_path / "out" / "archive.warc.gz").is_file()
    assert verify(tmp_path / "out", log) == 0


def test_depth_limits_crawl(server, tmp_path):
    cfg = Config(start_url=server, out_dir=tmp_path / "out", mode="site", depth=1, max_pages=2)
    log = Log(quiet=True)
    Grabber(cfg, log).run()
    assert log.stats.snapshot()["pages"] == 2


def test_page_mode_skips_links(server, tmp_path):
    cfg = Config(start_url=server, out_dir=tmp_path / "out", mode="page")
    Grabber(cfg, Log(quiet=True)).run()
    assert (tmp_path / "out" / "index.html").is_file()
    assert not (tmp_path / "out" / "a.html").exists()


def test_dry_run_writes_only_snapshots(server, tmp_path):
    cfg = Config(start_url=server, out_dir=tmp_path / "out", mode="page", dry_run=True)
    result = Grabber(cfg, Log(quiet=True)).run()
    assert result.assets >= 2


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("http://x/a/", "page"),
        ("http://x/a.css", "asset"),
        ("mailto:a@b.c", "skip"),
    ],
)
def test_classify(url, kind):
    assert classify(url) == kind


def test_budget_stops_run(server, tmp_path):
    cfg = Config(start_url=server, out_dir=tmp_path / "out", mode="page", max_total_bytes=10)
    log = Log(quiet=True)
    Grabber(cfg, log).run()
    assert log.stats.snapshot()["failures"] >= 1


def test_resume_keeps_existing_files(server, tmp_path):
    cfg = Config(start_url=server, out_dir=tmp_path / "out", mode="page")
    Grabber(cfg, Log(quiet=True)).run()
    again = Config(start_url=server, out_dir=tmp_path / "out", mode="page", resume=True)
    Grabber(again, Log(quiet=True)).run()
    assert (tmp_path / "out" / "index.html").is_file()


def test_manifest_entry_stub_for_deep_start(server, tmp_path):
    cfg = Config(start_url=server + "a.html", out_dir=tmp_path / "out", mode="page")
    Grabber(cfg, Log(quiet=True)).run()
    stub = (tmp_path / "out" / "index.html").read_text("utf-8")
    assert "url=a.html" in stub
    assert Path(tmp_path / "out" / "a.html").is_file()


def test_throttled_asset_is_retried(tmp_path):
    hits = {"n": 0}

    class Throttled(RangeHandler):
        def do_GET(self) -> None:
            if self.path == "/robots.txt":
                body = b"User-agent: *\nAllow: /\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/img.png":
                hits["n"] += 1
                if hits["n"] <= 2:
                    self.send_error(403)
                    return
                body = b"\x89PNG\r\n\x1a\n" + b"z" * 16
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            body = b'<img src="/img.png">'
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    port = free_port()
    httpd = ThreadingServer(("127.0.0.1", port), Throttled)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        cfg = Config(start_url=f"http://127.0.0.1:{port}/", out_dir=tmp_path / "out", mode="static")
        log = Log(quiet=True)
        Grabber(cfg, log).run()
        assert hits["n"] >= 3
        assert (tmp_path / "out" / "img.png").is_file()
        assert log.stats.snapshot()["failures"] == 0
    finally:
        httpd.shutdown()
        httpd.server_close()
