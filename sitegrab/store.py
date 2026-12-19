"""Persist fetched bytes under the output root and record what happened."""

from __future__ import annotations

import hashlib
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from .config import Config
from .net import sniff_type
from .report import Log, Stats
from .urlmap import UrlMap, is_text_type


@dataclass
class Asset:
    url: str
    local: str
    content_type: str
    size: int
    status: int
    sha256: str
    kind: str = "asset"
    rewritten: bool = False
    note: str = ""

    def as_json(self) -> dict:
        return {
            "url": self.url,
            "file": self.local,
            "content_type": self.content_type,
            "bytes": self.size,
            "status": self.status,
            "sha256": self.sha256,
            "kind": self.kind,
            "note": self.note,
        }


@dataclass
class Failure:
    url: str
    error: str
    kind: str = "asset"

    def as_json(self) -> dict:
        return {"url": self.url, "error": self.error, "kind": self.kind}


class Store:
    def __init__(self, cfg: Config, log: Log, urlmap: UrlMap, stats: Stats) -> None:
        self.cfg = cfg
        self.log = log
        self.urlmap = urlmap
        self.stats = stats
        self.root = urlmap.root
        self.assets: list[Asset] = []
        self.failures: list[Failure] = []
        self.text_files: list[tuple[Path, str]] = []
        self._saved: dict[str, Asset] = {}
        self._lock = threading.Lock()
        self._text_lock = threading.Lock()
        self.total_bytes = 0

    def save(
        self,
        url: str,
        body: bytes,
        content_type: str = "",
        status: int = 200,
        kind: str = "asset",
        dedupe: bool = True,
    ) -> Asset | None:
        if dedupe:
            with self._lock:
                existing = self._saved.get(self.urlmap.key(url))
                if existing:
                    return existing

        content_type = sniff_type(body, content_type)
        limit = self.cfg.max_video_bytes if content_type.startswith(("video/", "audio/")) else self.cfg.max_bytes
        if len(body) > limit:
            body = body[:limit]
            kind_note = "truncated"
        else:
            kind_note = ""

        with self._lock:
            if self.total_bytes + len(body) > self.cfg.max_total_bytes:
                note = "skipped: total budget reached"
                self.failures.append(Failure(url, note, kind))
                self.stats.add("failures")
                return Asset(url, "", content_type, len(body), status, "", kind, note=note)
            self.total_bytes += len(body)

        path = self.urlmap.register(url, content_type)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(body)
        os.replace(tmp, path)

        asset = Asset(
            url=url,
            local=path.relative_to(self.root).as_posix(),
            content_type=content_type,
            size=len(body),
            status=status,
            sha256=hashlib.sha256(body).hexdigest(),
            kind=kind,
            note=kind_note,
        )
        with self._lock:
            self._saved[self.urlmap.key(url)] = asset
            self.assets.append(asset)

        if is_text_type(content_type):
            with self._text_lock:
                self.text_files.append((path, url))

        self.stats.add_bytes(len(body))
        self.stats.add("videos" if content_type.startswith("video/") else "assets")
        self.log.event("asset", {"url": url, "bytes": len(body)})
        self.log.progress()
        return asset

    def save_text(self, url: str, text: str, kind: str, content_type: str = "text/html") -> Asset | None:
        return self.save(url, text.encode("utf-8"), content_type, kind=kind)

    def adopt(
        self,
        url: str,
        path: Path,
        content_type: str,
        kind: str = "video",
        note: str = "",
    ) -> Asset | None:
        """Record a file another tool wrote, binding the source URL to that path."""
        try:
            path.relative_to(self.root)
        except ValueError:
            return None
        size = path.stat().st_size
        digest = _hash_file(path)
        asset = Asset(url, path.relative_to(self.root).as_posix(), content_type, size, 200, digest, kind, note=note)
        with self._lock:
            self._saved[self.urlmap.key(url)] = asset
            self.assets.append(asset)
            self.total_bytes += size
        self.stats.add_bytes(size)
        self.stats.add("videos")
        self.log.event("video", {"url": url, "bytes": size})
        return asset

    def fail(self, url: str, error: str, kind: str = "asset") -> None:
        with self._lock:
            self.failures.append(Failure(url, error, kind))
        self.stats.add("failures")
        self.log.event("fail", {"url": url, "error": error})

    def skip(self, url: str, reason: str) -> None:
        self.stats.add("skipped")
        self.log.debug(f"skip {url}: {reason}")

    def has(self, url: str) -> bool:
        return self.urlmap.key(url) in self._saved

    def asset_for(self, url: str) -> Asset | None:
        with self._lock:
            return self._saved.get(self.urlmap.key(url))

    def rehash(self, asset: Asset) -> None:
        path = self.root / asset.local
        try:
            asset.sha256 = _hash_file(path)
            asset.size = path.stat().st_size
        except OSError:
            pass

    def local_for(self, url: str) -> Path | None:
        local = self.urlmap.local(url)
        return self.root / local if local else None


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
