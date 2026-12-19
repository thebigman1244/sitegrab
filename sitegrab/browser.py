"""Headless Chromium capture: post-JS DOM, assets, video, screenshots, MHTML."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .config import Config
from .errors import MissingDependency
from .platform import find_chrome, install_hint
from .report import Log
from .robots import RobotsCache
from .urlmap import is_text_type

ACCEPT_SELECTORS = [
    "#onetrust-accept-btn-handler",
    "button#accept-all",
    "button[aria-label*='Accept' i]",
    "button[title*='Accept' i]",
    "[class*='cookie'] button[class*='accept' i]",
    "[id*='cookie'] button[id*='accept' i]",
    "button:has-text('Accept all')",
    "button:has-text('Accept All')",
    "button:has-text('Accept')",
    "button:has-text('Got it')",
    "button:has-text('Agree')",
]

AUTOSCROLL = """
async (pause) => {
  const step = Math.max(window.innerHeight * 0.85, 400);
  const limit = Math.min(document.body ? document.body.scrollHeight : 0, 120000);
  let y = 0;
  while (y < limit) {
    y += step;
    window.scrollTo(0, y);
    await new Promise(r => setTimeout(r, pause));
    if (y > (document.body ? document.body.scrollHeight : 0) + step) break;
  }
  window.scrollTo(0, 0);
  await new Promise(r => setTimeout(r, 250));
}
"""

FORCE_EAGER = """
() => {
  let n = 0;
  for (const el of document.querySelectorAll('img[loading="lazy"], iframe[loading="lazy"]')) {
    el.loading = 'eager'; n++;
  }
  for (const el of document.querySelectorAll('[data-src], [data-lazy], [data-bg]')) {
    const v = el.getAttribute('data-src') || el.getAttribute('data-lazy') || el.getAttribute('data-bg');
    if (v && el.tagName === 'IMG' && !el.src) el.src = v;
    if (v && el.getAttribute('data-bg')) el.style.backgroundImage = `url("${v}")`;
    n++;
  }
  for (const v of document.querySelectorAll('video')) {
    try { v.preload = 'auto'; v.muted = true; v.play && v.play().catch(() => {}); } catch (e) {}
  }
  return n;
}
"""

COMPUTED = """
() => {
  const props = ['display','position','visibility','opacity','color','background-color',
    'background-image','font-family','font-size','font-weight','font-style','line-height',
    'letter-spacing','text-align','text-transform','width','height','max-width','min-width',
    'margin','padding','border','border-radius','box-shadow','flex','flex-direction',
    'grid-template-columns','grid-template-rows','gap','align-items','justify-content',
    'object-fit','overflow','z-index','transform','filter','clip-path','aspect-ratio'];
  const out = {};
  let i = 0;
  for (const el of document.querySelectorAll('body *')) {
    if (!(el instanceof HTMLElement || el instanceof SVGElement)) continue;
    const cs = getComputedStyle(el);
    const record = {};
    for (const prop of props) {
      const value = cs.getPropertyValue(prop);
      if (value && value !== 'none' && value !== 'normal' && value !== 'auto') record[prop] = value;
    }
    const id = 'sg' + (i++);
    el.setAttribute('data-sg-id', id);
    out[id] = record;
  }
  return out;
}
"""

FREEZE_SHADOW = """
() => {
  let n = 0;
  const collect = (root) => {
    let css = '';
    for (const sheet of root.adoptedStyleSheets || []) {
      try { for (const rule of sheet.cssRules) css += rule.cssText + '\\n'; } catch (e) {}
    }
    return css;
  };
  const walk = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (!el.shadowRoot) continue;
      walk(el.shadowRoot);
      const css = collect(el.shadowRoot);
      el.setAttribute('data-sg-shadow', '1');
      for (const child of el.shadowRoot.children) child.setAttribute('data-sg-frozen', '1');
      const tpl = document.createElement('template');
      tpl.setAttribute('shadowrootmode', el.shadowRoot.mode || 'open');
      tpl.innerHTML = (css ? '<style>' + css + '</style>' : '') + el.shadowRoot.innerHTML;
      el.appendChild(tpl);
      n++;
    }
  };
  walk(document);
  return n;
}
"""

DEHYDRATE_SHADOW = """
(() => {
  // Components either hydrate the frozen nodes (keep them) or render a fresh
  // copy beside them (drop the frozen ones). Keep whichever set is fuller.
  const height = (nodes) => nodes.reduce((sum, n) => sum + n.getBoundingClientRect().height, 0);
  const prune = () => {
    for (const host of document.querySelectorAll('[data-sg-shadow]')) {
      const root = host.shadowRoot;
      if (!root) continue;
      const frozen = [...root.children].filter((n) => n.hasAttribute('data-sg-frozen'));
      const fresh = [...root.children].filter(
        (n) => !n.hasAttribute('data-sg-frozen') && n.tagName !== 'STYLE'
      );
      if (!frozen.length || !fresh.length) continue;
      const doomed = height(fresh) > height(frozen) + 8 ? frozen : fresh;
      for (const node of doomed) node.remove();
    }
  };
  const run = () => { prune(); setTimeout(prune, 1200); setTimeout(prune, 3500); };
  if (document.readyState === 'complete') run();
  else addEventListener('load', run);
})();
"""

MEDIA_JS = """
() => {
  const out = {videos: [], sources: [], posters: [], manifests: []};
  for (const v of document.querySelectorAll('video')) {
    if (v.currentSrc) out.videos.push(v.currentSrc);
    if (v.src) out.videos.push(v.src);
    if (v.poster) out.posters.push(v.poster);
  }
  for (const s of document.querySelectorAll('video source, audio source')) {
    if (s.src) out.sources.push(s.src);
  }
  for (const p of performance.getEntriesByType('resource')) {
    const n = p.name || '';
    if (/\\.m3u8(\\?|$)|\\.mpd(\\?|$)|\\.mp4(\\?|$)|\\.webm(\\?|$)|\\.m4s(\\?|$)/i.test(n)) out.manifests.push(n);
  }
  return out;
}
"""


@dataclass
class Resource:
    url: str
    status: int
    content_type: str
    body: bytes = b""
    truncated: bool = False
    note: str = ""


def _unique(values: list[str]) -> list[str]:
    out, seen = [], set()
    for value in values:
        if not value or value in seen or value.startswith(("data:", "blob:")):
            continue
        seen.add(value)
        out.append(value)
    return out


def _channel() -> str | None:
    return "chrome"


def _noop_fetch(url: str, referer: str | None = None):
    raise RuntimeError("robots fetch unavailable in renderer")


_ = (urlsplit, is_text_type, Path)


@dataclass
class Capture:
    url: str
    final_url: str = ""
    status: int = 0
    dom: str = ""
    title: str = ""
    resources: list[Resource] = field(default_factory=list)
    video_urls: list[str] = field(default_factory=list)
    poster_urls: list[str] = field(default_factory=list)
    manifest_urls: list[str] = field(default_factory=list)
    screenshot: Path | None = None
    mhtml: Path | None = None
    pdf: Path | None = None
    computed: Path | None = None
    frames: list[tuple[str, Capture]] = field(default_factory=list)
    error: str = ""


IN_PAGE_FETCH = """
async (url) => {
  const response = await fetch(url, {credentials: 'include', referrerPolicy: 'strict-origin-when-cross-origin'});
  const buffer = await response.arrayBuffer();
  const bytes = new Uint8Array(buffer);
  let binary = '';
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + step));
  }
  return {status: response.status, type: response.headers.get('content-type') || '', b64: btoa(binary)};
}
"""


class Renderer:
    """One Chromium instance reused for every page in a run."""

    def __init__(self, cfg: Config, log: Log, robots: RobotsCache | None = None) -> None:
        self.cfg = cfg
        self.log = log
        self.robots = robots
        self._pw = None
        self._browser = None
        self._fetched: set[str] = set()

    def __enter__(self) -> Renderer:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise MissingDependency(
                "playwright", "rendered capture", f"install with: {install_hint('playwright')}"
            ) from exc
        self._pw = sync_playwright().start()
        self._browser = self._launch()
        return self

    def _launch(self):
        import os

        headed = os.environ.get("SITEGRAB_HEADED", "").lower() in ("1", "true", "yes")
        base = {"headless": not headed}
        attempts = [dict(base)]
        channel = _channel()
        if channel:
            attempts.append({**base, "channel": channel})
        chrome = find_chrome()
        if chrome:
            attempts.append({**base, "executable_path": chrome})

        errors = []
        for kwargs in attempts:
            try:
                return self._pw.chromium.launch(args=[
                    "--disable-blink-features=AutomationControlled",
                    "--hide-scrollbars",
                    "--mute-audio",
                    "--autoplay-policy=no-user-gesture-required",
                ], **kwargs)
            except Exception as exc:  # noqa: BLE001 - try the next browser build
                errors.append(f"{kwargs.get('channel') or kwargs.get('executable_path') or 'bundled'}: {exc}")
        raise MissingDependency(
            "chromium",
            "rendered capture",
            "run: python -m playwright install chromium\n  tried: " + " | ".join(errors[-2:]),
        )

    def __exit__(self, *exc_info) -> None:
        for closer in (self._browser, self._pw):
            try:
                closer.close() if hasattr(closer, "close") else closer.stop()  # type: ignore[union-attr]
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        self.__exit__()

    def _context(self):
        width, height = self.cfg.viewport
        context = self._browser.new_context(
            viewport={"width": width, "height": height},
            device_scale_factor=self.cfg.device_scale,
            user_agent=self.cfg.user_agent,
            locale="en-US",
            timezone_id="UTC",
            bypass_csp=True,
            ignore_https_errors=True,
            service_workers="block",
            accept_downloads=True,
            extra_http_headers=self.cfg.headers or None,
        )
        if self.cfg.cookies:
            for chunk in self.cfg.cookies.split(";"):
                if "=" not in chunk:
                    continue
                name, value = chunk.split("=", 1)
                context.add_cookies([{
                    "name": name.strip(), "value": value.strip(),
                    "url": self.cfg.start_url,
                }])
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        return context

    def capture(self, url: str, depth: int = 0) -> Capture:
        if self.robots and not self.robots.allowed(url, _noop_fetch):
            self.log.detail(f"robots disallows {url}; grabbing anyway (best effort)")

        result = Capture(url=url)
        context = self._context()
        page = context.new_page()
        page.set_default_timeout(self.cfg.timeout * 1000)
        seen: dict[str, Resource] = {}
        net: dict[str, object] = {}

        def on_response(response) -> None:
            try:
                ctype = (response.headers or {}).get("content-type", "")
                seen[response.url] = Resource(response.url, response.status, ctype.split(";")[0].lower())
                net[response.url] = response
            except Exception:  # noqa: BLE001
                pass

        page.on("response", on_response)
        page.on("requestfailed", lambda r: self.log.debug(f"request failed: {r.url}"))

        try:
            response = page.goto(url, wait_until="domcontentloaded", referer=None)
            result.status = response.status if response else 0
            result.final_url = page.url
            try:
                page.wait_for_load_state("networkidle", timeout=min(self.cfg.timeout * 1000, 20000))
            except Exception:  # noqa: BLE001 - busy sites never go idle
                self.log.debug(f"networkidle timeout: {url}")

            if self.cfg.accept_cookies:
                self._accept_cookies(page)

            try:
                page.evaluate(FORCE_EAGER)
            except Exception:  # noqa: BLE001
                pass

            if self.cfg.autoscroll:
                try:
                    page.evaluate(AUTOSCROLL, self.cfg.scroll_pause_ms)
                except Exception:  # noqa: BLE001
                    pass

            if self.cfg.wait_for:
                try:
                    page.wait_for_selector(self.cfg.wait_for, timeout=self.cfg.timeout * 1000)
                except Exception:  # noqa: BLE001
                    self.log.warn(f"selector never appeared: {self.cfg.wait_for}")

            if self.cfg.wait_ms:
                page.wait_for_timeout(self.cfg.wait_ms)

            result.title = page.title()
            frozen = self._freeze_shadow(page)
            if frozen:
                self.log.detail(f"declarative shadow roots: {frozen}")
            result.dom = page.content()
            result.resources = list(seen.values())

            media = self._media(page)
            result.video_urls = _unique(media.get("videos", []) + media.get("sources", []))
            result.poster_urls = _unique(media.get("posters", []))
            result.manifest_urls = _unique(media.get("manifests", []))
            result.resources.extend(
                Resource(url, 200, "") for url in result.poster_urls if url not in seen
            )
            result.resources = self._harvest(context, page, page.url, result.resources, net)

            if self.cfg.computed_styles:
                result.computed = self._dump_computed(page)
            if self.cfg.mhtml:
                result.mhtml = self._dump_mhtml(context, page)
            if self.cfg.pdf:
                result.pdf = self._dump_pdf(page)
            if self.cfg.screenshot:
                result.screenshot = self._dump_screenshot(page)

            if self.cfg.frames and depth > 0:
                result.frames = self._capture_frames(page, depth)
        except Exception as exc:  # noqa: BLE001 - keep whatever was captured
            result.error = f"{type(exc).__name__}: {exc}"
            self.log.warn(f"capture problem on {url}: {result.error}")
        finally:
            try:
                page.close()
                context.close()
            except Exception:  # noqa: BLE001
                pass
        return result

    def _accept_cookies(self, page) -> None:
        for selector in ACCEPT_SELECTORS:
            try:
                locator = page.locator(selector).first
                if locator.count() and locator.is_visible(timeout=700):
                    locator.click(timeout=1200)
                    page.wait_for_timeout(350)
                    return
            except Exception:  # noqa: BLE001
                continue

    def _media(self, page) -> dict:
        try:
            return page.evaluate(MEDIA_JS) or {}
        except Exception:  # noqa: BLE001
            return {}

    def _freeze_shadow(self, page) -> int:
        """Bake open shadow roots into <template shadowrootmode> for offline replay."""
        try:
            return int(page.evaluate(FREEZE_SHADOW) or 0)
        except Exception:  # noqa: BLE001
            return 0

    def _dump_computed(self, page) -> Path | None:
        out = self.cfg.out_dir / "_snapshot" / "computed-styles.json"
        try:
            data = page.evaluate(COMPUTED)
        except Exception:  # noqa: BLE001
            return None
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, separators=(",", ":")), "utf-8")
        return out

    def _dump_screenshot(self, page) -> Path | None:
        out = self.cfg.out_dir / "_snapshot" / "screenshot.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            page.screenshot(path=str(out), full_page=True, animations="disabled")
            return out
        except Exception as exc:  # noqa: BLE001
            self.log.debug(f"screenshot failed: {exc}")
            return None

    def _dump_pdf(self, page) -> Path | None:
        out = self.cfg.out_dir / "_snapshot" / "page.pdf"
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            page.pdf(path=str(out), print_background=True, prefer_css_page_size=True)
            return out
        except Exception as exc:  # noqa: BLE001
            self.log.debug(f"pdf failed: {exc}")
            return None

    def _dump_mhtml(self, context, page) -> Path | None:
        out = self.cfg.out_dir / "_snapshot" / "page.mhtml"
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            session = context.new_cdp_session(page)
            snapshot = session.send("Page.captureSnapshot", {"format": "mhtml"})
            out.write_text(snapshot.get("data", ""), "utf-8")
            session.detach()
            return out
        except Exception as exc:  # noqa: BLE001
            self.log.debug(f"mhtml failed: {exc}")
            return None

    def _capture_frames(self, page, depth: int) -> list[tuple[str, Capture]]:
        frames = []
        for frame in page.frames[1:]:
            frame_url = frame.url
            if not frame_url.startswith(("http://", "https://")):
                continue
            self.log.detail(f"iframe {frame_url}")
            try:
                html = frame.content()
            except Exception:  # noqa: BLE001
                continue
            child = Capture(url=frame_url, final_url=frame_url, status=200, dom=html)
            frames.append((frame_url, child))
        return frames

    def _harvest(
        self, context, page, referer: str, resources: list[Resource], net: dict[str, object]
    ) -> list[Resource]:
        """Keep the bytes the page already loaded, fetch only what it did not."""
        from .media import is_stream

        out: list[Resource] = []
        for res in resources:
            if not res.url.startswith(("http://", "https://")):
                continue
            if res.url in self._fetched:
                continue
            self._fetched.add(res.url)
            if len(out) >= self.cfg.max_assets:
                self.log.debug("asset cap reached for this page")
                break
            if is_stream(res.url, res.content_type):
                out.append(Resource(res.url, res.status, res.content_type))
                continue

            status, content_type, body = 0, res.content_type, b""

            loaded = net.get(res.url)
            if loaded is not None and 200 <= getattr(loaded, "status", 0) < 300:
                try:
                    body = loaded.body()  # type: ignore[attr-defined]
                    status = loaded.status  # type: ignore[attr-defined]
                    content_type = (
                        (loaded.headers or {}).get("content-type", "")  # type: ignore[attr-defined]
                        .split(";")[0]
                        .lower()
                    )
                except Exception:  # noqa: BLE001
                    body, status = b"", 0

            if not body:
                status = status or 0
                for attempt in range(4):
                    response = None
                    try:
                        response = context.request.get(
                            res.url,
                            headers=self._asset_headers(res.url, referer),
                            timeout=min(self.cfg.timeout, 60) * 1000,
                            fail_on_status_code=False,
                        )
                        status = response.status
                        content_type = response.headers.get("content-type", "").split(";")[0].lower()
                        body = response.body()
                    except Exception:  # noqa: BLE001
                        status = 0
                    if status and status not in (403, 408, 429, 500, 502, 503):
                        break
                    if attempt == 3:
                        break
                    wait = 1.2 * (2**attempt)
                    retry_after = (response.headers.get("retry-after") if response else "") or ""
                    if retry_after.strip().isdigit():
                        wait = min(float(retry_after.strip()), 30.0)
                    time.sleep(wait)

            # Cloudflare and friends challenge bare API clients; a real in-page
            # fetch carries the same fingerprint as the document itself.
            if not status or status >= 400:
                fetched = self._in_page_fetch(page, res.url)
                if fetched:
                    status, content_type, body = fetched

            cut = len(body) > self.cfg.max_bytes
            out.append(
                Resource(res.url, status, content_type, body[: self.cfg.max_bytes] if cut else body, cut)
            )
        return out

    def _in_page_fetch(self, page, url: str) -> tuple[int, str, bytes] | None:
        try:
            data = page.evaluate(IN_PAGE_FETCH, url)
        except Exception:  # noqa: BLE001
            return None
        if not isinstance(data, dict):
            return None
        try:
            body = base64.b64decode(data.get("b64", ""))
        except (ValueError, TypeError):
            return None
        return int(data.get("status", 0)), (data.get("type") or "").split(";")[0].lower(), body

    def _asset_headers(self, url: str, referer: str) -> dict[str, str]:
        """Look like the document's own subresource requests, not an API client."""
        from .media import is_segment

        suffix = Path(urlsplit(url).path).suffix.lower()
        if suffix in (".css",):
            accept, dest = "text/css,*/*;q=0.1", "style"
        elif suffix in (".js", ".mjs"):
            accept, dest = "*/*", "script"
        elif suffix in (".woff", ".woff2", ".ttf", ".otf"):
            accept, dest = "*/*", "font"
        elif suffix in (".m3u8", ".mpd", ".ts") or is_segment(url):
            accept, dest = "*/*", "empty"
        else:
            accept, dest = "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8", "image"
        return {
            "Referer": referer,
            "Accept": accept,
            "Sec-Fetch-Dest": dest,
            "Sec-Fetch-Mode": "no-cors",
            "Sec-Fetch-Site": "same-origin",
        }

    def fetch_resource(self, context_page, url: str, referer: str) -> tuple[bytes, str, int]:
        """Download one asset through the browser's cookie jar."""
        response = context_page.request.get(
            url,
            headers={"Referer": referer},
            timeout=self.cfg.timeout * 1000,
            fail_on_status_code=False,
        )
        body = response.body()
        return body, response.headers.get("content-type", ""), response.status
