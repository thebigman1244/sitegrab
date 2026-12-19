from __future__ import annotations

import functools
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sitegrab.config import Config
from sitegrab.errors import RobotsDenied, ScopeError
from sitegrab.net import Fetcher, sniff_type
from sitegrab.packaging import verify, zip_dir
from sitegrab.report import Log
from sitegrab.robots import RobotsCache
from sitegrab.server import RangeHandler, ThreadingServer, _parse_range, free_port


def make_cfg(tmp_path: Path, **kwargs) -> Config:
    return Config(start_url="https://example.com/docs/index.html", out_dir=tmp_path, **kwargs)


def test_scope_rules(tmp_path):
    cfg = make_cfg(tmp_path)
    assert cfg.in_scope("https://example.com/other")
    assert cfg.in_scope("https://www.example.com/other")
    assert not cfg.in_scope("https://cdn.example.net/a.js")
    assert cfg.in_scope("https://cdn.example.net/a.js") is False


def test_cross_domain_and_filters(tmp_path):
    cfg = make_cfg(tmp_path, cross_domain=True, same_host_only=False)
    assert cfg.in_scope("https://cdn.example.net/a.js")
    cfg = make_cfg(tmp_path, exclude=[])
    cfg.exclude = [__import__("re").compile(r"/private/")]
    assert not cfg.in_scope("https://example.com/private/x")
    assert cfg.in_scope("https://example.com/public/x")


def test_bad_scheme():
    with pytest.raises(ScopeError):
        Config(start_url="ftp://x.test/", out_dir=Path("/tmp/x"))


def test_allow_prefixes_for_deep_path(tmp_path):
    cfg = make_cfg(tmp_path)
    assert cfg.allow_prefixes() == ["/docs/"]


def test_sniff_beats_wrong_header():
    assert sniff_type(b"\x89PNG\r\n\x1a\n" + b"0" * 20, "text/plain") == "image/png"
    assert sniff_type(b"<!DOCTYPE html><html>", "application/octet-stream") == "text/html"
    assert sniff_type(b"function x(){ }", "") == "text/javascript"
    assert sniff_type(b'{"a":1}', "") == "application/json"


class Local:
    """Tiny http server fixture."""

    def __init__(self, routes: dict[str, tuple[int, dict, bytes]]):
        class Handler(RangeHandler):
            def __init__(self, *a, **kw):
                super().__init__(*a, directory=str(Path.cwd()), **kw)

            def do_GET(self):
                entry = routes.get(self.path.split("?")[0])
                if not entry:
                    self.send_error(404)
                    return
                status, headers, body = entry
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()

    def url(self, path="/"):
        return f"http://127.0.0.1:{self.port}{path}"


def test_fetch_and_retry_headers(tmp_path):
    with Local({"/a.txt": (200, {"Content-Type": "text/plain"}, b"hello")}) as server:
        cfg = make_cfg(tmp_path)
        fetcher = Fetcher(cfg, Log(quiet=True))
        try:
            result = fetcher.get(server.url("/a.txt"))
            assert result.ok and result.body == b"hello"
            assert result.content_type == "text/plain"
            assert fetcher.get(server.url("/missing")).status == 404
        finally:
            fetcher.close()


def test_size_cap(tmp_path):
    with Local({"/big": (200, {}, b"x" * 5000)}) as server:
        cfg = make_cfg(tmp_path, max_bytes=1000)
        fetcher = Fetcher(cfg, Log(quiet=True))
        try:
            result = fetcher.get(server.url("/big"))
            assert len(result.body) == 1000 and result.truncated
        finally:
            fetcher.close()


def test_robots(tmp_path):
    rules = b"User-agent: *\nDisallow: /private\n"
    with Local({"/robots.txt": (200, {"Content-Type": "text/plain"}, rules)}) as server:
        cfg = make_cfg(tmp_path)
        fetcher = Fetcher(cfg, Log(quiet=True))
        robots = RobotsCache(Log(quiet=True))
        try:
            assert robots.allowed(server.url("/ok"), fetcher.get_raw)
            assert not robots.allowed(server.url("/private/x"), fetcher.get_raw)
            with pytest.raises(RobotsDenied):
                robots.require(server.url("/private/x"), fetcher.get_raw)
        finally:
            fetcher.close()


def test_range_parse():
    assert _parse_range("bytes=0-99", 1000) == (0, 99)
    assert _parse_range("bytes=900-", 1000) == (900, 999)
    assert _parse_range("bytes=-100", 1000) == (900, 999)
    assert _parse_range("bytes=5000-", 1000)[0] is None


def test_zip_name_keeps_dots(tmp_path):
    root = tmp_path / "example.com-20260101-120000"
    root.mkdir()
    (root / "a.txt").write_text("x")
    assert zip_dir(root).name == "example.com-20260101-120000.zip"


def test_zip_and_verify(tmp_path):
    root = tmp_path / "grab"
    (root / "_report").mkdir(parents=True)
    (root / "a.txt").write_text("hello")
    (root / "_report" / "manifest.json").write_text(json.dumps(
        {"assets": [{"file": "a.txt", "sha256": __import__("hashlib").sha256(b"hello").hexdigest()}],
         "pages": []}
    ))
    archive = zip_dir(root)
    assert archive.is_file()
    log = Log(quiet=True)
    assert verify(root, log) == 0
    (root / "a.txt").write_text("changed")
    assert verify(root, log) == 1
    (root / "a.txt").unlink()
    assert verify(root, log, strict=True) == 1
    _ = ThreadingServer(("127.0.0.1", 0), RangeHandler)


def test_server_range_request(tmp_path):
    (tmp_path / "v.mp4").write_bytes(b"0123456789" * 10)
    port = free_port()
    handler = functools.partial(RangeHandler, directory=str(tmp_path))
    httpd = ThreadingServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/v.mp4", headers={"Range": "bytes=5-9"}
        )
        with urllib.request.urlopen(request) as response:
            assert response.status == 206
            assert response.read() == b"56789"
            assert response.headers["Accept-Ranges"] == "bytes"
    finally:
        httpd.shutdown()
        httpd.server_close()
