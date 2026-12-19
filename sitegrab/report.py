"""Terminal output: levels, counters, and a quiet progress line."""

from __future__ import annotations

import json
import sys
import threading
import time
from dataclasses import dataclass, field

from .platform import IS_TTY

RESET = "\033[0m"
DIM = "\033[2m"
RED = "\033[31m"
YELLOW = "\033[33m"
GREEN = "\033[32m"
CYAN = "\033[36m"
BOLD = "\033[1m"


@dataclass
class Stats:
    pages: int = 0
    assets: int = 0
    bytes: int = 0
    failures: int = 0
    skipped: int = 0
    videos: int = 0
    started: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, key: str, n: int = 1) -> None:
        with self.lock:
            setattr(self, key, getattr(self, key) + n)

    def add_bytes(self, n: int) -> None:
        with self.lock:
            self.bytes += n

    def snapshot(self) -> dict[str, float | int]:
        with self.lock:
            return {
                "pages": self.pages,
                "assets": self.assets,
                "bytes": self.bytes,
                "failures": self.failures,
                "skipped": self.skipped,
                "videos": self.videos,
                "elapsed": round(time.time() - self.started, 1),
            }


class Log:
    def __init__(self, verbose: int = 0, quiet: bool = False) -> None:
        self.verbose_level = verbose
        self.quiet = quiet
        self.stats = Stats()
        self._line_len = 0
        self._progress_lock = threading.Lock()
        self._last_progress = 0.0
        self.color = IS_TTY and not quiet

    def _paint(self, text: str, color: str) -> str:
        return f"{color}{text}{RESET}" if self.color else text

    def out(self, text: str = "") -> None:
        if not self.quiet:
            self._clear_progress()
            print(text, flush=True)

    def info(self, text: str) -> None:
        self.out(text)

    def ok(self, text: str) -> None:
        self.out(f"{self._paint('ok', GREEN)} {text}")

    def warn(self, text: str) -> None:
        print(f"{self._paint('warn', YELLOW)} {text}", file=sys.stderr, flush=True)

    def error(self, text: str) -> None:
        print(f"{self._paint('error', RED)} {text}", file=sys.stderr, flush=True)

    def debug(self, text: str) -> None:
        if self.verbose_level >= 2:
            print(self._paint(f"  {text}", DIM), file=sys.stderr, flush=True)

    def detail(self, text: str) -> None:
        if self.verbose_level >= 1:
            print(self._paint(f"  {text}", DIM), file=sys.stderr, flush=True)

    def counter(self, text: str, force: bool = False) -> None:
        """Rewrite one status line in place instead of scrolling the terminal."""
        if not IS_TTY or self.quiet:
            return
        now = time.monotonic()
        if not force and now - self._last_progress < 0.08:
            return
        self._last_progress = now
        with self._progress_lock:
            pad = max(self._line_len - len(text), 0)
            sys.stderr.write("\r" + text + " " * pad)
            sys.stderr.flush()
            self._line_len = len(text)

    def _clear_progress(self) -> None:
        if self._line_len:
            with self._progress_lock:
                sys.stderr.write("\r" + " " * self._line_len + "\r")
                sys.stderr.flush()
                self._line_len = 0

    def finish_progress(self) -> None:
        if self._line_len:
            with self._progress_lock:
                sys.stderr.write("\r" + " " * self._line_len + "\n")
                sys.stderr.flush()
                self._line_len = 0

    def progress(self) -> None:
        s = self.stats.snapshot()
        self.counter(
            f"{self._paint('grabbing', CYAN)} pages {s['pages']}  files {s['assets']}  "
            f"{human_size(s['bytes'])}  failed {s['failures']}"
        )

    def event(self, kind: str, payload: dict) -> None:
        if self.json_output:
            line = {"event": kind, **payload}
            print(json.dumps(line, ensure_ascii=False), flush=True)
            return
        url = payload.get("url", "")
        if kind == "page":
            self.detail(f"page {url}")
        elif kind == "asset":
            self.detail(f"{payload.get('bytes', 0):>8}  {url}")
        elif kind == "fail":
            self.debug(f"fail {url} :: {payload.get('error', '')}")
        elif kind == "video":
            self.detail(f"video {url}")

    json_output = False


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def human_time(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    minutes, secs = divmod(int(seconds), 60)
    if minutes < 60:
        return f"{minutes}m {secs}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m"
