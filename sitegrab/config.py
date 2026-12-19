"""Run configuration shared by every engine."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from . import USER_AGENT
from .errors import ScopeError

# Query parameters that only tag traffic; dropping them stops duplicate mirrors.
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "utm_id", "utm_name", "utm_cid", "utm_reader", "utm_referrer", "utm_social",
    "fbclid", "gclid", "gclsrc", "dclid", "msclkid", "twclid", "igshid",
    "mc_cid", "mc_eid", "yclid", "_hsenc", "_hsmi", "vero_id", "ref_src",
    "ref_url", "spm", "scid", "wickedid", "oly_anon_id", "oly_enc_id",
}

DEFAULT_PORTS = {"http": 80, "https": 443}


@dataclass
class Config:
    start_url: str
    out_dir: Path
    mode: str = "page"  # page | site | static
    depth: int = 0
    max_pages: int = 1
    max_assets: int = 20_000
    concurrency: int = 6
    delay: float = 0.0
    timeout: float = 45.0
    max_bytes: int = 64 * 1024 * 1024
    max_total_bytes: int = 4 * 1024 * 1024 * 1024
    max_video_bytes: int = 2 * 1024 * 1024 * 1024
    viewport: tuple[int, int] = (1440, 900)
    device_scale: float = 1.0
    wait_ms: int = 1200
    wait_for: str | None = None
    autoscroll: bool = True
    scroll_pause_ms: int = 320
    accept_cookies: bool = True
    user_agent: str = USER_AGENT
    headers: dict[str, str] = field(default_factory=dict)
    cookies: str | None = None
    include: list[re.Pattern[str]] = field(default_factory=list)
    exclude: list[re.Pattern[str]] = field(default_factory=list)
    cross_domain: bool = False
    same_host_only: bool = True
    robots: bool = True
    strip_tracking: bool = True
    follow_sitemaps: bool = True
    warc: bool = True
    zip_output: bool = False
    serve: bool = False
    open_when_done: bool = False
    screenshot: bool = True
    pdf: bool = False
    mhtml: bool = True
    media: bool = True
    video: bool = True
    frames: bool = True
    iframe_depth: int = 1
    computed_styles: bool = False
    resume: bool = False
    dry_run: bool = False
    json_output: bool = False
    verbose: int = 0
    quiet: bool = False
    zip_name: str | None = None
    site_host: str = ""

    def __post_init__(self) -> None:
        parts = urlsplit(self.start_url)
        if parts.scheme not in ("http", "https"):
            raise ScopeError(f"only http(s) URLs work, got {parts.scheme or 'nothing'}: {self.start_url}")
        if not parts.hostname:
            raise ScopeError(f"missing host in {self.start_url}")
        self.site_host = parts.hostname.lower()
        self.out_dir = Path(self.out_dir).expanduser()

    @property
    def origin(self) -> tuple[str, str, int]:
        parts = urlsplit(self.start_url)
        return (
            parts.scheme,
            (parts.hostname or "").lower(),
            parts.port or DEFAULT_PORTS.get(parts.scheme, 0),
        )

    def in_scope(self, url: str) -> bool:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            return False
        host = (parts.hostname or "").lower()
        if self.same_host_only and not self.cross_domain:
            same = host == self.site_host or host.removeprefix("www.") == self.site_host.removeprefix("www.")
            if not same:
                return False
        if self.include and not any(p.search(url) for p in self.include):
            return False
        if self.exclude and any(p.search(url) for p in self.exclude):
            return False
        return True

    def allow_prefixes(self) -> list[str]:
        """Restrict a site crawl to the entry directory unless it starts at the root."""
        parts = urlsplit(self.start_url)
        path = parts.path
        if path.endswith(("/", ".html", ".htm", ".php", ".asp", ".aspx")) or "." not in path.rsplit("/", 1)[-1]:
            base = path if path.endswith("/") else path.rsplit("/", 1)[0] + "/"
        else:
            base = path.rsplit("/", 1)[0] + "/"
        return [base]
