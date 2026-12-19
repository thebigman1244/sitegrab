"""Local preview server: correct MIME types plus byte ranges for video seeking."""

from __future__ import annotations

import functools
import http.server
import mimetypes
import os
import socket
import socketserver
import threading
from pathlib import Path

from .platform import open_url

EXTRA_TYPES = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".m4a": "audio/mp4",
    ".m3u8": "application/vnd.apple.mpegurl",
    ".mpd": "application/dash+xml",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".avif": "image/avif",
    ".webmanifest": "application/manifest+json",
    ".wasm": "application/wasm",
    ".mjs": "text/javascript",
    ".js": "text/javascript",
    ".svg": "image/svg+xml",
    ".ts": "video/mp2t",
    ".vtt": "text/vtt",
}

CHUNK = 512 * 1024


class RangeHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **mimetypes.types_map,
        **EXTRA_TYPES,
        "": "application/octet-stream",
    }

    def log_message(self, fmt: str, *args) -> None:
        if getattr(self.server, "verbose", False):
            super().log_message(fmt, *args)

    def send_head(self):
        path = Path(self.translate_path(self.path))
        if path.is_dir():
            return super().send_head()
        if not path.is_file():
            return super().send_head()

        size = path.stat().st_size
        range_header = self.headers.get("Range")
        if not range_header or not range_header.startswith("bytes="):
            handle = path.open("rb")
            self.send_response(200)
            self.send_header("Content-Type", self.guess_type(str(path)))
            self.send_header("Content-Length", str(size))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return handle

        start, end = _parse_range(range_header, size)
        if start is None:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return None

        handle = path.open("rb")
        handle.seek(start)
        length = end - start + 1
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        return _Limited(handle, length)


class _Limited:
    """Read wrapper so copyfile stops at the requested range."""

    def __init__(self, handle, remaining: int) -> None:
        self.handle = handle
        self.remaining = remaining

    def read(self, size: int = -1) -> bytes:
        if self.remaining <= 0:
            return b""
        want = min(size if size and size > 0 else CHUNK, self.remaining)
        data = self.handle.read(want)
        self.remaining -= len(data)
        return data

    def close(self) -> None:
        self.handle.close()


def _parse_range(header: str, size: int) -> tuple[int | None, int]:
    try:
        spec = header.split("=", 1)[1].split(",", 1)[0].strip()
        first, _, last = spec.partition("-")
        if first == "":
            length = int(last)
            if length <= 0:
                return None, 0
            return max(size - length, 0), size - 1
        start = int(first)
        end = int(last) if last else size - 1
    except (ValueError, IndexError):
        return None, 0
    if start >= size:
        return None, 0
    return start, min(end, size - 1)


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(root: Path, port: int = 8000, bind: str = "127.0.0.1", verbose: bool = False,
          open_browser: bool = False) -> None:
    root = root.resolve()
    handler = functools.partial(RangeHandler, directory=str(root))
    try:
        httpd = ThreadingServer((bind, port), handler)
    except OSError as exc:
        raise SystemExit(f"cannot bind {bind}:{port}: {exc}") from exc
    httpd.verbose = verbose  # type: ignore[attr-defined]

    host = "127.0.0.1" if bind in ("0.0.0.0", "::") else bind
    url = f"http://{host}:{httpd.server_port}/"
    print(f"serving {root}")
    print(f"open: {url}")
    print("Ctrl+C stops the server")
    if open_browser:
        threading.Timer(0.6, open_url, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


_ = os
