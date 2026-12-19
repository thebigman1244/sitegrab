"""Minimal WARC 1.1 writer: one gzip member per record, payload hashed."""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import uuid
from datetime import datetime, timezone
from pathlib import Path

WARC_VERSION = "WARC/1.1"
CRLF = "\r\n"


def _digest(data: bytes) -> str:
    return "sha256:" + base64.b32encode(hashlib.sha256(data).digest()).decode()


class WarcWriter:
    def __init__(self, path: Path, software: str) -> None:
        self.path = path
        self.software = software
        self.fh = path.open("wb")
        self.records = 0
        self._write_record(
            "warcinfo",
            {"Content-Type": "application/warc-fields"},
            f"software: {software}\r\nformat: WARC File Format 1.1\r\n".encode(),
            payload_digest=False,
        )

    def _write_record(
        self,
        record_type: str,
        headers: dict[str, str],
        body: bytes,
        uri: str = "",
        payload_digest: bool = True,
        extra: dict[str, str] | None = None,
    ) -> None:
        head = [WARC_VERSION, f"WARC-Type: {record_type}"]
        if uri:
            head.append(f"WARC-Target-URI: {uri}")
        head.append(f"WARC-Date: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}")
        head.append(f"WARC-Record-ID: <urn:uuid:{uuid.uuid4()}>")
        for key, value in (extra or {}).items():
            head.append(f"{key}: {value}")
        if payload_digest:
            head.append(f"WARC-Payload-Digest: {_digest(body)}")
        head.append(f"WARC-Block-Digest: {_digest(body)}")
        for key, value in headers.items():
            head.append(f"{key}: {value}")
        head.append(f"Content-Length: {len(body)}")

        raw = (CRLF.join(head) + CRLF * 2).encode("utf-8") + body + CRLF.encode() * 2
        buffer = io.BytesIO()
        with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as gz:
            gz.write(raw)
        self.fh.write(buffer.getvalue())
        self.records += 1

    def request(self, url: str, method: str = "GET", headers: dict[str, str] | None = None) -> None:
        lines = [f"{method} {url} HTTP/1.1"]
        for key, value in (headers or {}).items():
            lines.append(f"{key}: {value}")
        payload = (CRLF.join(lines) + CRLF * 2).encode("utf-8")
        self._write_record(
            "request", {"Content-Type": "application/http; msgtype=request"}, payload, uri=url,
            extra={"WARC-Concurrent-To": "placeholder"},
        )

    def response(
        self,
        url: str,
        status: int,
        headers: dict[str, str],
        body: bytes,
        request_headers: dict[str, str] | None = None,
    ) -> None:
        self.request(url, headers=request_headers)
        lines = [f"HTTP/1.1 {status} {_reason(status)}"]
        for key, value in headers.items():
            lines.append(f"{key}: {value}")
        payload = (CRLF.join(lines) + CRLF * 2).encode("utf-8") + body
        self._write_record(
            "response", {"Content-Type": "application/http; msgtype=response"}, payload, uri=url,
        )

    def close(self) -> None:
        self._write_record(
            "warcinfo",
            {"Content-Type": "application/warc-fields"},
            b"operator: closed\r\n",
            payload_digest=False,
        )
        self.fh.close()


_REASONS = {
    200: "OK", 201: "Created", 204: "No Content", 301: "Moved Permanently",
    302: "Found", 303: "See Other", 304: "Not Modified", 307: "Temporary Redirect",
    308: "Permanent Redirect", 400: "Bad Request", 401: "Unauthorized",
    403: "Forbidden", 404: "Not Found", 410: "Gone", 429: "Too Many Requests",
    500: "Internal Server Error", 502: "Bad Gateway", 503: "Service Unavailable",
}


def _reason(status: int) -> str:
    return _REASONS.get(status, "Unknown")
