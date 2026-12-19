"""Deterministic URL -> local path mapping that survives Windows, macOS and Linux."""

from __future__ import annotations

import hashlib
import mimetypes
import posixpath
import re
import threading
from pathlib import Path
from urllib.parse import unquote, urldefrag, urljoin, urlsplit, urlunsplit

from .config import DEFAULT_PORTS, TRACKING_PARAMS
from .platform import sanitize_segment, shorten_path

EXT_BY_TYPE = {
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "text/css": ".css",
    "text/javascript": ".js",
    "application/javascript": ".js",
    "application/x-javascript": ".js",
    "application/json": ".json",
    "application/ld+json": ".json",
    "application/xml": ".xml",
    "text/xml": ".xml",
    "image/svg+xml": ".svg",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/avif": ".avif",
    "image/bmp": ".bmp",
    "image/x-icon": ".ico",
    "image/vnd.microsoft.icon": ".ico",
    "font/woff": ".woff",
    "font/woff2": ".woff2",
    "font/ttf": ".ttf",
    "font/otf": ".otf",
    "application/font-woff2": ".woff2",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/x-matroska": ".mkv",
    "video/mp2t": ".ts",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/webm": ".weba",
    "application/pdf": ".pdf",
    "application/zip": ".zip",
    "application/wasm": ".wasm",
    "application/rss+xml": ".xml",
    "application/atom+xml": ".xml",
    "application/manifest+json": ".webmanifest",
    "text/plain": ".txt",
}

TEXT_TYPES = {
    "text/html", "application/xhtml+xml", "text/css", "text/javascript",
    "application/javascript", "application/x-javascript", "application/json",
    "application/ld+json", "image/svg+xml", "application/xml", "text/xml",
    "application/manifest+json", "application/rss+xml", "application/atom+xml",
}

BINARY_HINTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico", ".woff",
                ".woff2", ".ttf", ".otf", ".mp4", ".webm", ".mov", ".mkv", ".ts",
                ".mp3", ".m4a", ".ogg", ".wav", ".pdf", ".zip", ".wasm"}

ASSET_DIR = "_assets"
_ABSOLUTE_PATH = re.compile(r"^(?:/|[A-Za-z]:/)")


def strip_tracking(url: str) -> str:
    parts = urlsplit(url)
    if not parts.query:
        return url
    kept = [
        pair
        for pair in parts.query.split("&")
        if pair and pair.split("=", 1)[0].lower() not in TRACKING_PARAMS
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "&".join(kept), parts.fragment))


def normalize(url: str) -> str:
    """Comparison key: no fragment, no default port, lowercase host, tracking removed."""
    url, _ = urldefrag(url)
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    netloc = host
    if port and port != DEFAULT_PORTS.get(scheme):
        netloc = f"{host}:{port}"
    if parts.username:
        netloc = f"{parts.username}@{netloc}"
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))


def is_text_type(content_type: str) -> bool:
    base = content_type.split(";")[0].strip().lower()
    return base in TEXT_TYPES or base.startswith("text/")


class UrlMap:
    """Maps every URL to exactly one relative path under a root directory."""

    def __init__(self, root: Path, base_url: str, strip_query_tracking: bool = True) -> None:
        self.root = Path(root)
        self.root_posix = self.root.as_posix()
        self.base_url = base_url
        base = urlsplit(base_url)
        self.base_scheme = base.scheme.lower()
        self.base_host = (base.hostname or "").lower()
        self.base_port = base.port or DEFAULT_PORTS.get(self.base_scheme, 0)
        self.strip_query_tracking = strip_query_tracking
        self._paths: dict[str, str] = {}
        self._urls: dict[str, str] = {}
        self._lock = threading.Lock()

    def key(self, url: str) -> str:
        key = normalize(url.strip())
        return strip_tracking(key) if self.strip_query_tracking else key

    def _host_dir(self, parts) -> list[str]:
        host = (parts.hostname or "").lower()
        port = parts.port
        default = DEFAULT_PORTS.get(parts.scheme.lower(), 0)
        label = host if port in (None, 0, default) else f"{host}_{port}"
        if host == self.base_host and port in (None, 0, self.base_port):
            return []
        return ["_external", sanitize_segment(label)]

    def _candidate(self, url: str, content_type: str | None) -> list[str]:
        parts = urlsplit(url)
        raw = posixpath.normpath(unquote(parts.path)) if parts.path else "/"
        segments = [sanitize_segment(s) for s in raw.split("/") if s and s != "."]
        if not segments:
            segments = ["index.html"]
        elif parts.path.endswith("/"):
            segments.append("index.html")

        last = segments[-1]
        stem, dot, ext = last.rpartition(".")
        if not dot or not stem:
            stem, ext = last, ""

        known = (content_type or "").split(";")[0].strip().lower()
        guessed = EXT_BY_TYPE.get(known)
        if not guessed:
            mime, _ = mimetypes.guess_type(last)
            guessed = EXT_BY_TYPE.get(mime or "")
        if guessed and f".{ext.lower()}" not in {guessed, ".html", ".htm"}:
            # Server extensions like .php must not hide what the file really is.
            if f".{ext.lower()}" in {".php", ".asp", ".aspx", ".jsp", ".cgi", ".pl", ".do", "."}:
                ext = guessed.lstrip(".")
        if not ext:
            ext = "bin"

        suffix = ""
        if self._query_matters(url):
            suffix = "~" + hashlib.sha1(parts.query.encode()).hexdigest()[:8]

        name = sanitize_segment(f"{stem}{suffix}.{ext}")
        return [*self._host_dir(parts), *segments[:-1], name]

    def _query_matters(self, url: str) -> bool:
        query = urlsplit(url).query
        if not query:
            return False
        if not self.strip_query_tracking:
            return True
        return bool(urlsplit(strip_tracking(url)).query)

    def register(self, url: str, content_type: str | None = None) -> Path:
        key = self.key(url)
        with self._lock:
            existing = self._paths.get(key)
            if existing:
                return self.root / existing

            segments = self._candidate(url, content_type)
            candidate = "/".join(segments)
            if candidate in self._urls and self._urls[candidate] != key:
                stem, dot, ext = candidate.rpartition(".")
                tag = hashlib.sha1(key.encode()).hexdigest()[:10]
                candidate = f"{stem}~{tag}.{ext}" if dot else f"{candidate}~{tag}"
                if candidate in self._urls:
                    candidate = f"{ASSET_DIR}/{hashlib.sha1(key.encode()).hexdigest()}{Path(segments[-1]).suffix or '.bin'}"

            path = shorten_path(self.root / candidate)
            relative = path.relative_to(self.root).as_posix()
            self._paths[key] = relative
            self._urls[relative] = key
            return path

    def local(self, url: str) -> str | None:
        with self._lock:
            return self._paths.get(self.key(url))

    def force(self, url: str, path: Path) -> str:
        """Bind a URL to an exact path, for files written by external tools."""
        key = self.key(url)
        relative = path.relative_to(self.root).as_posix()
        with self._lock:
            self._paths[key] = relative
            self._urls[relative] = key
        return relative

    def has(self, url: str) -> bool:
        return self.local(url) is not None

    def url_for(self, relative: str) -> str | None:
        with self._lock:
            return self._urls.get(relative)

    def relative(self, base_page: str, target: str) -> str | None:
        """Link from one local page to another, keeping query and fragment."""
        local = self.local(target)
        if not local:
            return None
        start = posixpath.dirname(base_page) or "."
        rel = posixpath.relpath(local, start)
        parts = urlsplit(target)
        if parts.query and not self._query_matters(target):
            rel += f"?{parts.query}"
        frag = parts.fragment
        if frag:
            rel += f"#{frag}"
        return rel

    def _split(self, base_page: str) -> tuple[str, str]:
        if urlsplit(base_page).scheme in ("http", "https"):
            return base_page, self.local(base_page) or "index.html"
        local = base_page
        if _ABSOLUTE_PATH.match(local):
            local = posixpath.relpath(local, self.root_posix)
        return self.url_for(local) or self.base_url, local

    def resolve(self, base_page: str, ref: str, kind: str = "link") -> str:
        """Rewrite one reference to the saved copy.

        ``base_page`` may be a URL (source document) or a saved path (the file
        being rewritten). Unarchived targets stay as they were.
        """
        ref = ref.strip()
        if not ref or ref.startswith(("data:", "blob:", "javascript:", "mailto:", "tel:", "about:", "#")):
            return ref

        base_url, base_local = self._split(base_page)
        parts = urlsplit(ref)

        if parts.scheme in ("http", "https"):
            target = ref
        elif ref.startswith("//"):
            target = urljoin(base_url, ref)
        elif ref.startswith("/"):
            target = urljoin(base_url, ref)
        else:
            joined = posixpath.normpath(posixpath.join(posixpath.dirname(base_local), parts.path))
            return urlunsplit(("", "", posixpath.relpath(joined, posixpath.dirname(base_local) or "."), parts.query, parts.fragment))

        rewritten = self.relative(base_local, target)
        if rewritten is None:
            return ref
        return rewritten

    def as_dict(self) -> dict[str, str]:
        with self._lock:
            return dict(self._paths)


def is_binary(name: str, content_type: str | None = None) -> bool:
    if content_type:
        return not is_text_type(content_type)
    return Path(name).suffix.lower() in BINARY_HINTS


_WS = re.compile(r"\s+")


def collapse(text: str) -> str:
    return _WS.sub(" ", text).strip()
