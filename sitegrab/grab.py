"""Orchestration: scope rules, page queue, asset workers, post-processing."""

from __future__ import annotations

import queue
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import __version__
from .browser import Capture, Renderer
from .config import Config
from .errors import RobotsDenied
from .manifest import write_manifest, write_readme, write_report
from .media import is_segment, is_stream, page_video, save_stream
from .net import Fetcher
from .report import Log, human_size, human_time
from .rewrite import document_refs, nested_refs, rewrite_file
from .robots import RobotsCache
from .store import Store
from .urlmap import UrlMap
from .warc import WarcWriter

PAGE_SUFFIXES = {"", ".html", ".htm", ".xhtml", ".php", ".asp", ".aspx", ".jsp", ".do",
                 ".cgi", ".shtml", ".md", ".txt"}
ASSET_SUFFIXES = {
    ".css", ".js", ".mjs", ".json", ".xml", ".svg", ".png", ".jpg", ".jpeg", ".gif",
    ".webp", ".avif", ".ico", ".bmp", ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".mp4", ".webm", ".mov", ".mkv", ".m3u8", ".mpd", ".ts", ".mp3", ".m4a", ".ogg",
    ".wav", ".pdf", ".zip", ".wasm", ".webmanifest", ".vtt", ".srt", ".map",
}

BINARY_HOSTS = {"youtube.com", "youtu.be", "vimeo.com", "dailymotion.com", "twitch.tv"}


@dataclass
class Result:
    out_dir: Path
    pages: int = 0
    assets: int = 0
    bytes: int = 0
    failures: int = 0
    skipped: int = 0
    delivered: list[str] = field(default_factory=list)
    elapsed: float = 0.0
    stopped: bool = False
    entry: str = ""
    warnings: list[str] = field(default_factory=list)


class Grabber:
    def __init__(self, cfg: Config, log: Log) -> None:
        self.cfg = cfg
        self.log = log
        self.urlmap = UrlMap(cfg.out_dir, cfg.start_url, cfg.strip_tracking)
        self.store = Store(cfg, log, self.urlmap, log.stats)
        self.robots = RobotsCache(log, cfg.robots)
        self.fetcher = Fetcher(cfg, log, self.robots)
        self.renderer: Renderer | None = None
        self.warc: WarcWriter | None = None
        self._queued: set[str] = set()
        self._visited: set[str] = set()
        self._queue: queue.Queue[tuple[str, str, str] | None] = queue.Queue()
        self._warc_lock = threading.Lock()
        self._stop = threading.Event()
        self._workers: list[threading.Thread] = []
        self.warnings: list[str] = []
        self._deferred: dict[str, tuple[str, str]] = {}

    def stop(self) -> None:
        if not self._stop.is_set():
            self._stop.set()
            self.log.warn("stopping, finishing in-flight work")

    def run(self) -> Result:
        result = Result(out_dir=self.cfg.out_dir)
        started = time.time()
        try:
            self._prepare()
            if self.cfg.dry_run:
                self._dry_run(result)
            else:
                self._start_workers()
                try:
                    self._crawl()
                finally:
                    self._drain_workers()
                self._postprocess(result)
        finally:
            for closer in (self.renderer, self.fetcher, self.warc):
                if closer is not None:
                    try:
                        closer.close() if hasattr(closer, "close") else closer.__exit__(None, None, None)
                    except Exception:  # noqa: BLE001
                        pass
        result.elapsed = time.time() - started
        result.stopped = self._stop.is_set()
        return result

    def _prepare(self) -> None:
        out = self.cfg.out_dir
        out.mkdir(parents=True, exist_ok=True)
        (out / "_snapshot").mkdir(exist_ok=True)
        (out / "_report").mkdir(exist_ok=True)

        if self.cfg.resume:
            self._restore()
        if self.cfg.warc and not self.cfg.dry_run:
            self.warc = WarcWriter(out / "archive.warc.gz", f"sitegrab/{__version__}")

        if self.cfg.mode != "static":
            try:
                self.renderer = Renderer(self.cfg, self.log, self.robots)
                self.renderer.__enter__()
            except Exception as exc:  # noqa: BLE001
                self.log.warn(f"rendered capture unavailable ({exc}); falling back to static mode")
                self.renderer = None
            if self.renderer is None:
                self.warnings.append("rendered capture unavailable; JavaScript output may be missing")

    def _restore(self) -> None:
        import json

        manifest = self.cfg.out_dir / "_report" / "manifest.json"
        if not manifest.exists():
            return
        try:
            data = json.loads(manifest.read_text("utf-8"))
        except (OSError, ValueError):
            return
        for entry in data.get("assets", []):
            path = self.cfg.out_dir / entry.get("file", "")
            if not entry.get("url") or not path.is_file():
                continue
            self.urlmap.force(entry["url"], path)
            self.store._saved[self.urlmap.key(entry["url"])] = None  # type: ignore[assignment]
        self.log.detail(f"resumed with {len(data.get('assets', []))} known files")

    def _start_workers(self) -> None:
        for index in range(max(1, self.cfg.concurrency)):
            thread = threading.Thread(target=self._worker, name=f"asset-{index}", daemon=True)
            thread.start()
            self._workers.append(thread)

    def _drain_workers(self) -> None:
        for _ in self._workers:
            self._queue.put(None)
        for thread in self._workers:
            thread.join()

    def _worker(self) -> None:
        while not self._stop.is_set():
            item = self._queue.get()
            if item is None:
                return
            url, referer, kind = item
            try:
                self._download(url, referer, kind)
            except Exception as exc:  # noqa: BLE001 - one asset must not kill the run
                self.store.fail(url, f"{type(exc).__name__}: {exc}", kind)

    def _crawl(self) -> None:
        pending: list[tuple[str, int]] = [(self.cfg.start_url, 0)]
        if self.cfg.mode == "site" and self.cfg.follow_sitemaps:
            pending.extend((url, 1) for url in self._sitemap_urls())

        while pending and not self._stop.is_set():
            url, depth = pending.pop(0)
            if url in self._visited:
                continue
            if len(self._visited) >= self.cfg.max_pages:
                self.log.detail(f"page cap reached ({self.cfg.max_pages})")
                break
            self._visited.add(url)
            page = self._grab_page(url, depth)
            if not page:
                continue
            self.log.stats.add("pages")
            self.log.event("page", {"url": url})
            self.log.progress()

            if depth < self.cfg.depth:
                for link in page["links"]:
                    if link not in self._visited and len(pending) + len(self._visited) < self.cfg.max_pages:
                        pending.append((link, depth + 1))

    def _sitemap_urls(self) -> list[str]:
        urls: list[str] = []
        candidates = [urljoin(self.cfg.start_url, "/sitemap.xml")]
        candidates += self.robots.sitemaps(self.cfg.start_url)
        for index, sitemap in enumerate(dict.fromkeys(candidates)):
            if index > 3 or len(urls) > self.cfg.max_pages:
                break
            result = self.fetcher.get(sitemap, retries=1)
            if not result.ok:
                continue
            text = result.body.decode("utf-8", "replace")
            urls += [loc for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", text)
                     if self.cfg.in_scope(loc)]
        self.log.detail(f"sitemap pages: {len(urls)}")
        return urls[: self.cfg.max_pages]

    def _grab_page(self, url: str, depth: int) -> dict | None:
        if self.cfg.robots:
            try:
                self.robots.require(url, self.fetcher.get_raw)
            except RobotsDenied as exc:
                self.store.fail(url, str(exc), "page")
                return None

        if self.renderer:
            return self._grab_rendered(url, depth)
        return self._grab_static(url)

    def _grab_static(self, url: str) -> dict | None:
        response = self.fetcher.get(url, check_robots=False)
        if not response.ok:
            self.store.fail(url, response.error or f"HTTP {response.status}", "page")
            return None
        content_type = response.content_type
        if content_type and not (content_type.startswith("text/") or "html" in content_type):
            self._download(url, self.cfg.start_url, "asset", prefetched=response)
            return None

        text = response.body.decode("utf-8", "replace")
        asset = self.store.save_text(url, text, "page", content_type="text/html")
        self._record_warc(url, response)
        if asset is None:
            return None

        links, assets = self._split_refs(text, response.final_url or url)
        self._enqueue_assets(assets, url)
        return {"links": links, "file": asset.local}

    def _grab_rendered(self, url: str, depth: int) -> dict | None:
        capture: Capture = self.renderer.capture(url, self.cfg.iframe_depth if self.cfg.frames else 0)
        if capture.error and not capture.dom:
            self.store.fail(url, capture.error, "page")
            return None
        if capture.status >= 400:
            self.store.fail(url, f"HTTP {capture.status}", "page")

        asset = self.store.save_text(url, capture.dom, "page", content_type="text/html")
        if asset is None:
            return None
        self._write_snapshot(capture, asset.local)

        for resource in capture.resources:
            if not resource.url or resource.url in self._queued:
                continue
            if resource.body:
                self._persist(
                    resource.url,
                    resource.body,
                    resource.content_type,
                    status=resource.status,
                    kind="stream" if is_stream(resource.url, resource.content_type) else "asset",
                )
                if resource.truncated:
                    self.store.fail(resource.url, "truncated at --max-bytes", "asset")
                continue
            if resource.status and resource.status >= 400:
                if resource.status in (403, 429):
                    self._defer(resource.url, url, "asset")
                else:
                    self.store.fail(resource.url, f"HTTP {resource.status}", "asset")
                continue
            self._queue_asset(resource.url, url, "asset")

        for poster in capture.poster_urls:
            self._queue_asset(poster, url, "asset")

        for stream in capture.manifest_urls + capture.video_urls:
            self._queue_asset(stream, url, "video")

        for frame_url, frame in capture.frames:
            if frame.dom:
                self.store.save_text(frame_url, frame.dom, "page", content_type="text/html")

        links, assets = self._split_refs(capture.dom, capture.final_url or url)
        self._enqueue_assets(assets, url)
        return {"links": links, "file": asset.local}

    def _write_snapshot(self, capture: Capture, local_page: str) -> None:
        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", local_page.replace("/", "_"))[-120:]
        if stem.endswith((".html", ".htm")):
            stem = stem.rsplit(".", 1)[0]
        raw_dir = self.cfg.out_dir / "_snapshot" / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        (raw_dir / f"{stem}.html").write_text(capture.dom, "utf-8")

    def _split_refs(self, html: str, page_url: str) -> tuple[list[str], list[str]]:
        links: list[str] = []
        assets: list[str] = []
        for raw in sorted(document_refs(html)):
            if raw.startswith(("#", "javascript:", "mailto:", "tel:", "about:", "data:", "blob:")):
                continue
            absolute = urljoin(page_url, raw)
            if absolute.startswith("//"):
                absolute = f"{urlsplit(page_url).scheme}:{absolute}"
            if absolute.startswith(("data:", "blob:")):
                continue
            if not self.cfg.in_scope(absolute):
                continue
            kind = classify(absolute)
            if kind == "page":
                if self._page_prefix_ok(absolute):
                    links.append(absolute)
            elif kind == "asset":
                assets.append(absolute)
        return links, assets

    def _page_prefix_ok(self, url: str) -> bool:
        if not self.cfg.allow_prefixes() or urlsplit(self.cfg.start_url).path in ("", "/"):
            return True
        prefixes = self.cfg.allow_prefixes()
        path = urlsplit(url).path
        return any(path.startswith(prefix) for prefix in prefixes)

    def _enqueue_assets(self, assets: list[str], referer: str) -> None:
        for asset in assets:
            self._queue_asset(asset, referer, "asset")

    def _queue_asset(self, url: str, referer: str, kind: str) -> None:
        key = self.urlmap.key(url)
        if key in self._queued or self.store.has(url):
            return
        self._queued.add(key)
        self._queue.put((url, referer, kind))

    def _download(self, url: str, referer: str, kind: str, prefetched=None) -> None:
        if self._stop.is_set():
            return
        if self.store.has(url):
            return
        if self.cfg.robots and not self.robots.allowed(url, self.fetcher.get_raw):
            self.store.skip(url, "robots")
            return

        response = prefetched or self.fetcher.get(url, referer=referer, check_robots=False)
        if response.status in (403, 429) and response.body:
            self._defer(url, referer, kind)
            return
        if not response.ok:
            self.store.fail(url, response.error or f"HTTP {response.status}", kind)
            return
        self._record_warc(url, response)

        if is_stream(url, response.content_type):
            self._save_stream(url, response, referer)
            return

        kind = "page" if response.content_type.startswith("text/html") else kind
        self._persist(url, response.body, response.content_type, status=response.status, kind=kind)

    def _persist(self, url: str, body: bytes, content_type: str, status: int = 200,
                 kind: str = "asset") -> None:
        saved = self.store.save(url, body, content_type, status=status, kind=kind)
        if saved and content_type in ("text/css", "image/svg+xml", "text/javascript", "application/javascript"):
            for ref in nested_refs(body.decode("utf-8", "replace")):
                target = urljoin(url, ref)
                if self.cfg.in_scope(target):
                    self._queue_asset(target, url, "asset")

    def _save_stream(self, url: str, response, referer: str) -> None:
        # Media segments are cheap to keep raw; only manifests are worth remuxing.
        if is_segment(url) or not self.cfg.media:
            self.store.save(
                url, response.body, response.content_type or "video/mp2t",
                status=response.status, kind="segment" if is_segment(url) else "stream",
            )
            return
        target = self.urlmap.register(url, "video/mp4")
        if target.suffix.lower() not in (".mp4", ".webm", ".mkv"):
            target = target.with_suffix(".mp4")
        headers = {"User-Agent": self.cfg.user_agent, "Referer": referer}
        for key, value in self.cfg.headers.items():
            headers[key] = value
        if self.cfg.cookies:
            headers["Cookie"] = self.cfg.cookies
        if save_stream(url, target, self.log, headers):
            self.urlmap.force(url, target)
            self.store.adopt(url, target, "video/mp4", kind="video", note="remuxed stream")
        else:
            self.store.save(
                url, response.body, response.content_type or "application/vnd.apple.mpegurl",
                status=response.status, kind="stream",
            )
            self.store.fail(url, "stream could not be remuxed; manifest saved", "video")

    def _record_warc(self, url: str, response) -> None:
        if not self.warc:
            return
        with self._warc_lock:
            try:
                self.warc.response(url, response.status, response.headers, response.body)
            except Exception as exc:  # noqa: BLE001
                self.log.debug(f"warc write failed: {exc}")

    def _postprocess(self, result: Result) -> None:
        self._rewrite_all()
        self._retry_deferred()
        self._rewrite_all()
        self._inject_dehydrate()
        self._video_fallback()
        entry = self.urlmap.local(self.cfg.start_url)
        if entry and entry != "index.html":
            self._write_entry_stub(entry)

        self._write_outputs(result, entry)

    def _rewrite_all(self) -> None:
        for path, url in list(self.store.text_files):
            relative = path.relative_to(self.cfg.out_dir).as_posix()

            def resolver(_base: str, ref: str, kind: str = "link", _rel: str = relative) -> str:
                return self.urlmap.resolve(_rel, ref, kind)

            try:
                changed = rewrite_file(path, url, resolver)
            except Exception as exc:  # noqa: BLE001
                self.log.debug(f"rewrite failed {path}: {exc}")
                continue
            if changed:
                asset = self.store.asset_for(url)
                if asset:
                    asset.rewritten = True
                    self.store.rehash(asset)

    def _defer(self, url: str, referer: str, kind: str) -> None:
        self._deferred[url] = (referer, kind)

    def _retry_deferred(self) -> None:
        """Sites that throttle bursts often serve the same files a moment later."""
        if not self._deferred:
            return
        from concurrent.futures import ThreadPoolExecutor

        items = list(self._deferred.items())
        self.log.info(f"retrying {len(items)} throttled file(s)")
        pace = threading.Lock()
        gap = 0.2

        def worker(url: str, referer: str, kind: str) -> None:
            for attempt in range(2):
                with pace:
                    time.sleep(gap)
                if self._stop.is_set():
                    return
                response = self.fetcher.get(url, referer=referer, retries=0)
                if response.ok:
                    if is_stream(url, response.content_type):
                        self._save_stream(url, response, referer)
                    else:
                        self._persist(
                            url, response.body, response.content_type,
                            status=response.status, kind=kind,
                        )
                    self.log.detail(f"recovered {url}")
                    return
                if response.status not in (403, 408, 429, 500, 502, 503):
                    self.store.fail(url, response.error or f"HTTP {response.status}", kind)
                    return
                time.sleep(1.0 * (attempt + 1))
            self.store.fail(url, "HTTP 403 after retries", kind)

        with ThreadPoolExecutor(max_workers=max(1, min(4, self.cfg.concurrency))) as pool:
            list(pool.map(lambda item: worker(item[0], item[1][0], item[1][1]), items))
        self._deferred.clear()

    def _inject_dehydrate(self) -> None:
        """Add the shadow-DOM de-duplicator to pages that froze shadow roots."""
        from .browser import DEHYDRATE_SHADOW

        for asset in list(self.store.assets):
            if asset.kind != "page" or not asset.local.endswith((".html", ".htm")):
                continue
            path = self.cfg.out_dir / asset.local
            try:
                text = path.read_text("utf-8")
            except OSError:
                continue
            if "data-sg-shadow" not in text or "sg-dehydrate" in text:
                continue
            script = f'<script id="sg-dehydrate">{DEHYDRATE_SHADOW}</script>'
            if "</body>" in text:
                text = text.replace("</body>", script + "</body>", 1)
            else:
                text += script
            path.write_text(text, "utf-8")
            self.store.rehash(asset)

    def _video_fallback(self) -> None:
        """Player pages without a manifest: try yt-dlp when it is installed."""
        if not self.cfg.media or not self.cfg.video:
            return
        entry = self.urlmap.local(self.cfg.start_url)
        if not entry:
            return
        host = self.cfg.site_host
        if not any(host.endswith(known) for known in BINARY_HOSTS):
            return
        videos = page_video(self.cfg.start_url, self.cfg.out_dir / "video", self.log)
        for video in videos:
            self.store.adopt(f"{self.cfg.start_url}#video:{video.name}", video, "video/mp4", kind="video")
        if videos:
            self.log.ok(f"video saved: {videos[0].name}")

    def _write_entry_stub(self, entry: str) -> None:
        from html import escape

        stub = self.cfg.out_dir / "index.html"
        if stub.exists():
            return
        title = escape(self.cfg.start_url)
        link = escape(entry)
        stub.write_text(
            "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
            f"<title>{title}</title>"
            f"<meta http-equiv=\"refresh\" content=\"0; url={link}\">"
            f"<link rel=\"canonical\" href=\"{link}\"></head>"
            f"<body><p>Saved copy of <a href=\"{link}\">{title}</a></p></body></html>",
            "utf-8",
        )

    def _write_outputs(self, result: Result, entry: str | None) -> None:
        result.entry = entry or ""
        stats = self.log.stats.snapshot()
        result.assets = self.store.assets.__len__()
        result.bytes = int(stats["bytes"])
        result.failures = int(stats["failures"])
        result.skipped = int(stats["skipped"])
        result.pages = int(stats["pages"])
        result.warnings = self.warnings
        write_manifest(self.cfg, self.urlmap, self.store, entry)
        write_report(self.cfg, self.store, stats)
        write_readme(self.cfg, entry)
        if self.warc:
            self.warc.close()
            self.warc = None

    def _dry_run(self, result: Result) -> None:
        if self.renderer:
            capture = self.renderer.capture(self.cfg.start_url)
            links, assets = self._split_refs(capture.dom, self.cfg.start_url)
        else:
            response = self.fetcher.get(self.cfg.start_url)
            links, assets = self._split_refs(response.body.decode("utf-8", "replace"), self.cfg.start_url)
        result.pages = 1
        result.assets = len(assets)
        result.entry = f"{len(assets)} assets, {len(links)} in-scope links"
        self.log.out(f"dry run: {len(assets)} assets, {len(links)} links")
        for asset in assets[:40]:
            self.log.out(f"  {asset}")
        _ = (human_size, human_time)


def classify(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return "skip"
    suffix = Path(parts.path).suffix.lower()
    if suffix in ASSET_SUFFIXES:
        return "asset"
    if suffix in PAGE_SUFFIXES:
        return "page"
    if suffix and len(suffix) <= 5 and suffix not in (".xml",):
        return "asset"
    return "page"
