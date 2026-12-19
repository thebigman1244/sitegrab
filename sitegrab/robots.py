"""robots.txt handling with per-host caching."""

from __future__ import annotations

import threading
import urllib.robotparser
from urllib.parse import urlsplit

from . import USER_AGENT
from .errors import RobotsDenied
from .report import Log


class RobotsCache:
    def __init__(self, log: Log, enabled: bool = True) -> None:
        self.log = log
        self.enabled = enabled
        self._cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._lock = threading.Lock()

    def _parser(self, url: str, fetch) -> urllib.robotparser.RobotFileParser | None:
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        with self._lock:
            if root in self._cache:
                return self._cache[root]

        parser = urllib.robotparser.RobotFileParser()
        parser.set_url(f"{root}/robots.txt")
        try:
            result = fetch(f"{root}/robots.txt", referer=None)
            if result.status < 400 and result.body:
                parser.parse(result.body.decode("utf-8", "replace").splitlines())
            else:
                parser.parse([])
        except Exception:  # noqa: BLE001 - missing robots.txt must never block a grab
            parser.parse([])
        with self._lock:
            self._cache[root] = parser
        return parser

    def allowed(self, url: str, fetch, agent: str = USER_AGENT) -> bool:
        if not self.enabled:
            return True
        parser = self._parser(url, fetch)
        if parser is None:
            return True
        try:
            ok = parser.can_fetch(agent, url)
        except Exception:  # noqa: BLE001
            return True
        if not ok:
            self.log.detail(f"robots: {url}")
        return ok

    def require(self, url: str, fetch, agent: str = USER_AGENT) -> None:
        if not self.allowed(url, fetch, agent):
            raise RobotsDenied(f"robots.txt disallows {url}")

    def crawl_delay(self, url: str) -> float:
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        with self._lock:
            parser = self._cache.get(root)
        if not parser:
            return 0.0
        try:
            delay = parser.crawl_delay(USER_AGENT)
        except Exception:  # noqa: BLE001
            return 0.0
        return float(delay or 0.0)

    def sitemaps(self, url: str) -> list[str]:
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        with self._lock:
            parser = self._cache.get(root)
        if not parser:
            return []
        try:
            return list(parser.site_maps() or [])
        except Exception:  # noqa: BLE001
            return []
