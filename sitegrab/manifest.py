"""manifest.json, report.md and the human README written into every grab."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .config import Config
from .report import human_size
from .store import Store
from .urlmap import UrlMap

CAVEATS = [
    "Server-rendered pages reproduce exactly; single-page apps that fetch from an API on load may need the live origin for that step.",
    "Video served over MSE (blob: URLs) is saved as the underlying stream when one is visible in the network log.",
    "Lazy images only exist after the auto-scroll; raise `--scroll-pause` if a page loads them slowly.",
    "Login-only content needs cookies from `--cookie`, and some sites still block automated clients.",
]


def _rel(url: str) -> str:
    parts = urlsplit(url)
    return parts.netloc + parts.path


def write_manifest(cfg: Config, urlmap: UrlMap, store: Store, entry: str | None) -> Path:
    out = cfg.out_dir / "_report" / "manifest.json"
    pages = [asset.as_json() for asset in store.assets if asset.kind == "page"]
    data = {
        "tool": "sitegrab",
        "version": __version__,
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": cfg.start_url,
        "mode": cfg.mode,
        "entry": entry,
        "host": cfg.site_host,
        "options": {
            "depth": cfg.depth,
            "max_pages": cfg.max_pages,
            "viewport": list(cfg.viewport),
            "user_agent": cfg.user_agent,
            "robots": cfg.robots,
            "strip_tracking": cfg.strip_tracking,
            "media": cfg.media,
            "warc": cfg.warc,
        },
        "counts": {
            "pages": len(pages),
            "assets": len(store.assets) - len(pages),
            "failures": len(store.failures),
            "bytes": store.total_bytes,
        },
        "pages": pages,
        "assets": [asset.as_json() for asset in store.assets if asset.kind != "page"],
        "failures": [failure.as_json() for failure in store.failures],
        "files": _top_level(cfg.out_dir),
    }
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
    return out


def _top_level(root: Path) -> list[str]:
    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.name == "archive.warc.gz" or path == root / "_report" / "manifest.json":
            continue
        files.append(path.relative_to(root).as_posix())
    return files[:50_000]


def write_report(cfg: Config, store: Store, stats: dict) -> Path:
    out = cfg.out_dir / "_report" / "report.md"
    lines = [
        f"# Grab report: {_rel(cfg.start_url)}",
        "",
        f"- started: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- mode: {cfg.mode}",
        f"- pages: {stats['pages']}",
        f"- files: {stats['assets']}",
        f"- bytes: {human_size(stats['bytes'])}",
        f"- failures: {stats['failures']}",
        f"- time: {stats['elapsed']}s",
        "",
        "## Fidelity notes",
        "",
        *[f"- {line}" for line in CAVEATS],
        "",
    ]
    if store.failures:
        lines += ["## Failures", ""]
        for failure in store.failures[:500]:
            lines.append(f"- `{failure.url}` - {failure.error} ({failure.kind})")
        if len(store.failures) > 500:
            lines.append(f"- ... {len(store.failures) - 500} more in manifest.json")
        lines.append("")
    out.write_text("\n".join(lines), "utf-8")
    return out


def write_readme(cfg: Config, entry: str | None) -> Path:
    out = cfg.out_dir / "_report" / "README.txt"
    target = entry or "index.html"
    text = f"""sitegrab saved copy
===================

Source : {cfg.start_url}
Start  : {target}
Saved  : {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}

Open it
-------
Best fidelity with the built-in server, because video range requests and
some scripts only work over http:

    sitegrab serve .

Then open the printed URL. You can also double-click index.html, but
streamed video and a few scripts need the server.

What is here
------------
index.html            entry page (redirects to the saved copy)
_snapshot/            post-JS HTML, screenshot, MHTML, computed styles
_report/report.md     what worked, what failed, fidelity limits
_report/manifest.json  every file, hash and content type
archive.warc.gz       standards-compliant archive for replay tools

Tips
----
- Keep the folder together; pages link with relative paths.
- `sitegrab verify .` re-checks every hash.
- Re-run with `--resume` to fill gaps in a partial grab.
"""
    out.write_text(text, "utf-8")
    return out
