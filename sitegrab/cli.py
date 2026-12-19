"""Command line entry point."""

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .config import Config
from .errors import MissingDependency, ScopeError, SiteGrabError
from .grab import Grabber
from .manifest import CAVEATS
from .packaging import verify, zip_dir
from .platform import install_signal_handlers, open_path, open_url, platform_key
from .report import BOLD, CYAN, DIM, GREEN, RESET, Log, human_size, human_time
from .server import serve
from .urlmap import normalize

EXAMPLES = """examples
  sitegrab                 (prompt for a website in a terminal)
  sitegrab grab --help     (all download options)
  sitegrab example.com
  sitegrab https://example.com/docs --mode site --depth 3 --max-pages 80
  sitegrab https://example.com --mode static --out ./copy
  sitegrab https://example.com --cookie "session=abc" --wait-for "#app"
  sitegrab serve ./example.com-20260101-120000 --open
  sitegrab verify ./example.com-20260101-120000
  sitegrab doctor
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sitegrab",
        description="Save a whole web page or site for offline use, layout intact.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"sitegrab {__version__}")
    sub = parser.add_subparsers(dest="command")

    grab = sub.add_parser("grab", help="download a page or site (default)")
    grab.add_argument("url", help="http(s) URL to save")
    grab.add_argument("-o", "--out", type=Path, help="output folder")
    grab.add_argument("--mode", choices=("page", "site", "static"), default="page",
                      help="page: one page in a real browser (default); site: crawl links; "
                           "static: no browser, raw HTML and assets only")
    grab.add_argument("--depth", type=int, default=0, help="link depth for --mode site (default 4)")
    grab.add_argument("--max-pages", type=int, default=0, help="page cap for --mode site")
    grab.add_argument("--max-assets", type=int, default=20_000, help="assets per page")
    grab.add_argument("-j", "--concurrency", type=int, default=6, help="parallel downloads")
    grab.add_argument("--delay", type=float, default=0.0, help="seconds between requests")
    grab.add_argument("--timeout", type=float, default=45.0, help="per-request timeout")
    grab.add_argument("--max-bytes", type=int, default=64 * 1024 * 1024, help="per-file cap")
    grab.add_argument("--max-total-bytes", type=int, default=4 * 1024**3, help="run cap")
    grab.add_argument("--max-video-bytes", type=int, default=2 * 1024**3, help="per-video cap")
    grab.add_argument("--viewport", default="1440x900", help="browser size, WxH")
    grab.add_argument("--scale", type=float, default=1.0, help="device pixel ratio")
    grab.add_argument("--wait-ms", type=int, default=1200, help="settle time before capture")
    grab.add_argument("--wait-for", help="CSS selector that must appear before capture")
    grab.add_argument("--scroll-pause", type=int, default=320, help="ms per autoscroll step")
    grab.add_argument("--no-autoscroll", action="store_true", help="skip lazy-load scrolling")
    grab.add_argument("--no-cookie-banner", action="store_true", help="do not click consent buttons")
    grab.add_argument("--user-agent", default=None)
    grab.add_argument("-H", "--header", action="append", default=[], metavar="NAME:VALUE")
    grab.add_argument("--cookie", help="raw Cookie header value")
    grab.add_argument("--cookie-file", type=Path, help="Netscape cookies.txt")
    grab.add_argument("--include", action="append", default=[], metavar="REGEX")
    grab.add_argument("--exclude", action="append", default=[], metavar="REGEX")
    grab.add_argument("--cross-domain", action="store_true", help="allow other hosts")
    grab.add_argument("--no-robots", action="store_true", help="ignore robots.txt")
    grab.add_argument("--keep-tracking", action="store_true", help="do not strip utm_* params")
    grab.add_argument("--no-sitemaps", action="store_true", help="do not seed from sitemap.xml")
    grab.add_argument("--no-warc", action="store_true")
    grab.add_argument("--no-mhtml", action="store_true")
    grab.add_argument("--pdf", action="store_true", help="also print the page to PDF")
    grab.add_argument("--no-screenshot", action="store_true")
    grab.add_argument("--computed-styles", action="store_true", help="save computed CSS per node")
    grab.add_argument("--no-media", action="store_true", help="leave streams as manifests")
    grab.add_argument("--no-video", action="store_true", help="skip yt-dlp fallback")
    grab.add_argument("--no-frames", action="store_true", help="do not follow iframes")
    grab.add_argument("--zip", action="store_true", help="zip the finished folder")
    grab.add_argument("--serve", action="store_true", help="serve the result when done")
    grab.add_argument("--open", action="store_true", help="open the result when done")
    grab.add_argument("--resume", action="store_true", help="fill gaps in an existing grab")
    grab.add_argument("--dry-run", action="store_true", help="list what would be fetched")
    grab.add_argument("--json", action="store_true", help="machine-readable progress")
    grab.add_argument("-q", "--quiet", action="store_true")
    grab.add_argument("-v", "--verbose", action="count", default=0)

    serve_cmd = sub.add_parser("serve", help="serve a saved folder")
    serve_cmd.add_argument("folder", nargs="?", type=Path, default=Path("."))
    serve_cmd.add_argument("-p", "--port", type=int, default=8000)
    serve_cmd.add_argument("--bind", default="127.0.0.1")
    serve_cmd.add_argument("--open", action="store_true")
    serve_cmd.add_argument("-v", "--verbose", action="store_true")

    verify_cmd = sub.add_parser("verify", help="check every file hash against the manifest")
    verify_cmd.add_argument("folder", nargs="?", type=Path, default=Path("."))
    verify_cmd.add_argument("--strict", action="store_true", help="fail on missing files")
    verify_cmd.add_argument("-v", "--verbose", action="store_true")

    doctor = sub.add_parser("doctor", help="check the environment")
    doctor.add_argument("-v", "--verbose", action="store_true")

    install = sub.add_parser("install-deps", help="install the browser and media tools")
    install.add_argument("--no-media", action="store_true")
    return parser


def _default_out(url: str) -> Path:
    host = re.sub(r"[^A-Za-z0-9.-]+", "_", normalize(url).split("/")[2]).strip("_") or "site"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return Path.cwd() / f"{host}-{stamp}"


def _parse_viewport(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d{2,5})[xX](\d{2,5})", text.strip())
    if not match:
        raise argparse.ArgumentTypeError("viewport must look like 1440x900")
    return int(match.group(1)), int(match.group(2))


def _parse_headers(values: list[str]) -> dict[str, str]:
    headers = {}
    for value in values:
        if ":" not in value:
            raise ScopeError(f"header needs NAME:VALUE, got {value!r}")
        name, _, content = value.partition(":")
        headers[name.strip()] = content.strip()
    return headers


def _cookies(args) -> str | None:
    parts = []
    if args.cookie:
        parts.append(args.cookie)
    if args.cookie_file:
        try:
            for line in args.cookie_file.read_text("utf-8").splitlines():
                if line.startswith("#") or not line.strip():
                    continue
                fields = line.split("\t")
                if len(fields) >= 7:
                    parts.append(f"{fields[5]}={fields[6]}")
        except OSError as exc:
            raise ScopeError(f"cannot read cookie file: {exc}") from exc
    return "; ".join(parts) or None


def _config(args) -> Config:
    url = _website(args.url)
    out = args.out or _default_out(url)
    depth = max(args.depth, 0)
    if args.mode == "site" and depth == 0:
        depth = 4
    max_pages = args.max_pages or (1 if depth == 0 else 250)
    cfg = Config(
        start_url=url,
        out_dir=out,
        mode=args.mode,
        depth=depth,
        max_pages=max_pages,
        max_assets=args.max_assets,
        concurrency=max(args.concurrency, 1),
        delay=max(args.delay, 0.0),
        timeout=max(args.timeout, 3.0),
        max_bytes=args.max_bytes,
        max_total_bytes=args.max_total_bytes,
        max_video_bytes=args.max_video_bytes,
        viewport=_parse_viewport(args.viewport),
        device_scale=args.scale,
        wait_ms=max(args.wait_ms, 0),
        wait_for=args.wait_for,
        autoscroll=not args.no_autoscroll,
        scroll_pause_ms=args.scroll_pause,
        accept_cookies=not args.no_cookie_banner,
        user_agent=args.user_agent or Config.user_agent,
        headers=_parse_headers(args.header),
        cookies=_cookies(args),
        include=[re.compile(p) for p in args.include],
        exclude=[re.compile(p) for p in args.exclude],
        cross_domain=args.cross_domain,
        same_host_only=not args.cross_domain,
        robots=not args.no_robots,
        strip_tracking=not args.keep_tracking,
        follow_sitemaps=not args.no_sitemaps and args.mode == "site",
        warc=not args.no_warc,
        zip_output=args.zip,
        serve=args.serve,
        open_when_done=args.open,
        screenshot=not args.no_screenshot,
        pdf=args.pdf,
        mhtml=not args.no_mhtml,
        media=not args.no_media,
        video=not args.no_video,
        frames=not args.no_frames,
        computed_styles=args.computed_styles,
        resume=args.resume,
        dry_run=args.dry_run,
        json_output=args.json,
        verbose=args.verbose,
        quiet=args.quiet,
    )
    if cfg.mode == "site" and cfg.depth <= 0:
        cfg.depth = 4
    return cfg


def _website(value: str) -> str:
    value = value.strip()
    url = value if value.lower().startswith(("http://", "https://")) else f"https://{value}"
    try:
        parts = urlsplit(url)
        if (not parts.hostname or parts.hostname.startswith("-") or parts.port == 0
                or any(c.isspace() for c in parts.netloc)
                or ("://" in value.split("?", 1)[0] and url != value)):
            raise ValueError
    except ValueError:
        raise ScopeError("Enter a website like example.com or https://example.com/docs.") from None
    return parts.scheme + url[url.index(":"):]


def _prompt_url() -> str | None:
    print("SiteGrab | Save one page for offline viewing")
    print(f"Save location: {Path.cwd()}")
    print("For custom options, run sitegrab grab --help.")
    while True:
        try:
            value = input("Website URL (Enter to cancel): ").strip()
            if not value:
                return None
            return _website(value)
        except ScopeError as exc:
            print(exc)
        except EOFError:
            return None


def run_grab(args) -> int:
    cfg = None
    try:
        cfg = _config(args)
    except ScopeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    log = Log(cfg.verbose, cfg.quiet)
    log.json_output = cfg.json_output
    grabber = Grabber(cfg, log)

    interrupted = {"count": 0}

    def on_signal() -> None:
        interrupted["count"] += 1
        grabber.stop()
        if interrupted["count"] > 1:
            raise KeyboardInterrupt

    install_signal_handlers(on_signal)

    if not cfg.quiet and not cfg.json_output:
        log.info(f"{BOLD}sitegrab{RESET} {__version__}  {DIM}{platform_key()}{RESET}")
        log.info(f"target {cfg.start_url}")
        log.info(f"into   {cfg.out_dir}")
        if cfg.mode == "static":
            log.warn("static mode saves raw HTML only; JavaScript output will be missing")

    try:
        result = grabber.run()
    except MissingDependency as exc:
        log.error(str(exc))
        return 3
    except SiteGrabError as exc:
        log.error(str(exc))
        return 1
    except KeyboardInterrupt:
        log.warn("interrupted")
        return 130

    log.finish_progress()

    if cfg.zip_output and result.entry:
        archive = zip_dir(cfg.out_dir)
        log.ok(f"zip {archive.name} {human_size(archive.stat().st_size)}")

    if not cfg.quiet and not cfg.json_output:
        log.info("")
        log.info(
            f"{GREEN}saved{RESET} {result.pages} pages, {result.assets} files, "
            f"{human_size(result.bytes)} in {human_time(result.elapsed)}"
        )
        if result.failures:
            log.warn(f"{result.failures} item(s) failed, see _report/report.md")
        if result.skipped:
            log.info(f"{result.skipped} skipped by robots.txt")
        if result.stopped:
            log.warn("run was stopped early; use --resume to finish")
        log.info("")
        log.info(f"{CYAN}open it{RESET} sitegrab serve \"{cfg.out_dir}\"")
        log.info(f"{DIM}files{RESET}  {cfg.out_dir}")
        for note in CAVEATS[:2]:
            log.detail(note)

    if cfg.open_when_done:
        open_path(cfg.out_dir)
    if cfg.serve:
        try:
            serve(cfg.out_dir, open_browser=True)
        except KeyboardInterrupt:
            pass

    return 1 if result.failures and not result.assets else 0


def run_serve(args) -> int:
    if not args.folder.is_dir():
        print(f"error: {args.folder} is not a folder", file=sys.stderr)
        return 2
    serve(args.folder, port=args.port, bind=args.bind, verbose=args.verbose, open_browser=args.open)
    return 0


def run_verify(args) -> int:
    log = Log(1 if args.verbose else 0)
    return 1 if verify(args.folder, log, args.strict) else 0


def run_doctor(args) -> int:
    from . import doctor

    problems = doctor.print_checks(doctor.run_checks(), verbose=args.verbose)
    return 1 if problems else 0


def run_install(args) -> int:
    from . import doctor

    print("installing browser capture and media tools (may prompt for sudo)")
    return doctor.install(render=True, media=not args.no_media)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv and sys.stdin is not None and sys.stdin.isatty():
        try:
            url = _prompt_url()
        except KeyboardInterrupt:
            print()
            return 130
        if not url:
            return 0
        argv = ["grab", url]
    if argv and not argv[0].startswith("-") and argv[0] not in {"grab", "serve", "verify", "doctor", "install-deps"}:
        argv.insert(0, "grab")

    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    handlers = {
        "grab": run_grab,
        "serve": run_serve,
        "verify": run_verify,
        "doctor": run_doctor,
        "install-deps": run_install,
    }
    try:
        return handlers[args.command](args)
    except KeyboardInterrupt:
        print()
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())


_ = (os, open_url)
