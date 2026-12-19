"""HTTP fetching with throttling, retries and body-size limits."""

from __future__ import annotations

import gzip
import random
import threading
import time
import zlib
from dataclasses import dataclass, field

import httpx

from .config import Config
from .errors import MissingDependency
from .platform import install_hint
from .report import Log
from .robots import RobotsCache

RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504, 522, 524}


@dataclass
class Fetched:
    url: str
    final_url: str = ""
    status: int = 0
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    error: str = ""
    truncated: bool = False

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300 and not self.error

    @property
    def content_type(self) -> str:
        for key, value in self.headers.items():
            if key.lower() == "content-type":
                return value.split(";")[0].strip().lower()
        return ""

    def header(self, name: str) -> str:
        for key, value in self.headers.items():
            if key.lower() == name.lower():
                return value
        return ""


def sniff_type(body: bytes, declared: str = "") -> str:
    """Trust magic bytes over a lazy server's Content-Type."""
    head = body[:512]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:4] == b"wOFF":
        return "font/woff"
    if head[:4] == b"wOF2":
        return "font/woff2"
    if head[:5] == b"%PDF-":
        return "application/pdf"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "video/webm"
    if head[:4] == b"PK\x03\x04":
        return "application/zip"
    if head[:4] == b"\x00asm":
        return "application/wasm"
    if head[:2] == b"\x1f\x8b":
        return "application/gzip"
    if head.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")):
        return "text/html"
    if declared in ("application/octet-stream", "text/plain", "binary/octet-stream", ""):
        sample = head.lstrip()
        if sample.startswith(b"function") and b"{" in sample:
            return "text/javascript"
        if sample.startswith(b"{") or sample.startswith(b"["):
            return "application/json"
        if sample.startswith(b"<?xml"):
            return "application/xml"
    return declared


def _decompress(body: bytes, encoding: str) -> bytes:
    """Safety net for encodings httpx cannot decode without its optional libs."""
    encoding = (encoding or "").strip().lower()
    if not body or not encoding:
        return body
    try:
        if encoding == "gzip" and body[:2] == b"\x1f\x8b":
            return gzip.decompress(body)
        if encoding == "deflate":
            return zlib.decompress(body, zlib.MAX_WBITS | 32)
        if encoding == "zstd" and body[:4] == b"\x28\xb5\x2f\xfd":
            import zstandard

            return zstandard.ZstdDecompressor().decompress(body, max_output_size=512 * 1024 * 1024)
        if encoding == "br":
            import brotli

            return brotli.decompress(body)
    except Exception:  # noqa: BLE001 - already decoded, or library missing
        return body
    return body


class Fetcher:
    def __init__(self, cfg: Config, log: Log, robots: RobotsCache | None = None) -> None:
        self.cfg = cfg
        self.log = log
        self.robots = robots
        self._throttle_lock = threading.Lock()
        self._next_slot = 0.0
        self.client = httpx.Client(
            follow_redirects=True,
            timeout=httpx.Timeout(cfg.timeout, connect=min(cfg.timeout, 20.0)),
            headers=self._base_headers(),
            limits=httpx.Limits(max_connections=max(cfg.concurrency * 3, 12)),
            http2=True,
            verify=True,
        )
        self._closed = False

    def _base_headers(self) -> dict[str, str]:
        headers = {
            "User-Agent": self.cfg.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
        }
        headers.update(self.cfg.headers)
        if self.cfg.cookies:
            headers["Cookie"] = self.cfg.cookies
        return headers

    def _wait_turn(self) -> None:
        delay = self.cfg.delay
        if delay <= 0:
            return
        with self._throttle_lock:
            now = time.monotonic()
            if now < self._next_slot:
                sleep_for = self._next_slot - now
            else:
                sleep_for = 0.0
            self._next_slot = max(now, self._next_slot) + delay
        if sleep_for:
            time.sleep(sleep_for)

    def get(
        self,
        url: str,
        referer: str | None = None,
        max_bytes: int | None = None,
        check_robots: bool = False,
        retries: int = 3,
        range_header: str | None = None,
        method: str = "GET",
    ) -> Fetched:
        if check_robots and self.robots and not self.robots.allowed(url, self.get_raw):
            return Fetched(url=url, status=0, error="disallowed by robots.txt")

        limit = max_bytes if max_bytes is not None else self.cfg.max_bytes
        headers = {}
        if referer:
            headers["Referer"] = referer
        if range_header:
            headers["Range"] = range_header

        last = Fetched(url=url)
        for attempt in range(retries + 1):
            self._wait_turn()
            try:
                last = self._once(url, method, headers, limit)
            except httpx.HTTPError as exc:
                last = Fetched(url=url, error=f"{type(exc).__name__}: {exc}")
            if last.ok or last.status in (301, 302, 304, 404, 410, 403):
                return last
            if last.status not in RETRY_STATUS and not last.error:
                return last
            if attempt < retries:
                backoff = min(0.6 * (2**attempt) + random.uniform(0, 0.4), 8.0)
                self.log.debug(f"retry {attempt + 1}/{retries} in {backoff:.1f}s: {url} ({last.error or last.status})")
                time.sleep(backoff)
        return last

    def _once(self, url: str, method: str, headers: dict[str, str], limit: int) -> Fetched:
        result = Fetched(url=url)
        with self.client.stream(method, url, headers=headers) as response:
            result.status = response.status_code
            result.final_url = str(response.url)
            result.headers = {k: v for k, v in response.headers.items()}
            if method == "HEAD":
                return result
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_bytes():
                if not chunk:
                    continue
                total += len(chunk)
                if total > limit:
                    chunks.append(chunk[: max(limit - (total - len(chunk)), 0)])
                    result.truncated = True
                    break
                chunks.append(chunk)
            result.body = _decompress(b"".join(chunks), result.header("content-encoding"))
        return result

    def get_raw(self, url: str, referer: str | None = None) -> Fetched:
        return self.get(url, referer=referer, retries=1)

    def close(self) -> None:
        if not self._closed:
            self.client.close()
            self._closed = True


def require_httpx() -> None:
    try:
        import httpx  # noqa: F401
    except ImportError as exc:
        raise MissingDependency("httpx", "downloading", "install it with: pip install httpx") from exc


_ = install_hint
