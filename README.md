# sitegrab

[![CI](https://github.com/thebigman1244/sitegrab/actions/workflows/ci.yml/badge.svg)](https://github.com/thebigman1244/sitegrab/actions/workflows/ci.yml)

Save a web page — or an entire site — to disk exactly as it renders, then open it offline.
HTML, CSS, images, fonts, scripts, iframes, lazy-loaded media, and video all come down with
it. Links are rewritten to relative paths so the copy stands alone.

Works on macOS, Windows and Linux from one command.

```
sitegrab https://example.com
```

## What it does

- Drives a real headless Chromium, so the saved HTML is the **post-JavaScript DOM**, not the
  server's skeleton. Single-page apps save the way they look.
- Writes every asset it finds: stylesheets, images, `srcset` variants, fonts, lazy `data-src`
  attributes, CSS `url()` and `@import` targets, media fragments.
- Remuxes HLS/DASH streams to mp4 with ffmpeg, and hands player pages to yt-dlp when the
  player hides the stream.
- Rewrites every reference to a local relative path, and strips SRI/CORS attributes that
  would break offline.
- Keeps a fidelity bundle: raw post-JS HTML, full-page screenshot, MHTML, optional computed
  styles per node, and a PDF.
- Writes a WARC 1.1 archive, a hashed manifest, and a report of exactly what failed.
- Ships a preview server with byte-range support so `<video>` seeking works locally.

## Install

Requires Python 3.9+.

```sh
# macOS / Linux
python3 -m pip install "sitegrab[render]"
sitegrab install-deps

# Windows (PowerShell)
py -m pip install "sitegrab[render]"
py -m sitegrab install-deps
```

Or from a clone, without installing:

```sh
python3 -m pip install -e ".[render]"
```

There is also a bootstrap script per platform that does the whole setup in a venv:

```sh
./scripts/install.sh          # macOS / Linux
powershell -File scripts/install.ps1   # Windows
```

`sitegrab install-deps` fetches the Playwright Chromium build plus ffmpeg and yt-dlp.
Skip it and `sitegrab` still runs in `--mode static`.

### Per platform

| | macOS | Windows | Linux |
|---|---|---|---|
| Python | `brew install python` | [python.org](https://www.python.org/downloads/) or `winget install Python.Python.3.12` | `sudo apt install python3 python3-pip` |
| Browser engine | `pip install "sitegrab[render]" && sitegrab install-deps` | same | same (needs `--with-deps` extras, handled by the installer) |
| ffmpeg | `brew install ffmpeg` | `winget install Gyan.FFmpeg` | `sudo apt install ffmpeg` |
| Open a saved page | `sitegrab serve . --open` | same | same |

## Usage

```sh
sitegrab example.com                       # one page, rendered, with all its assets
sitegrab https://example.com/docs --mode site --depth 3 --max-pages 80
sitegrab https://example.com --out ./copy --pdf --computed-styles
sitegrab https://example.com --cookie "session=abc" --wait-for "#app"
sitegrab serve ./example.com-20260101-120000 --open
sitegrab verify ./example.com-20260101-120000
sitegrab doctor
```

`grab` is the default command, so the bare URL form works.

### Modes

| mode | engine | use for |
|---|---|---|
| `page` (default) | Chromium | a single page, rendered, with assets and media |
| `site` | Chromium | crawling in-scope links to `--depth`, with page cap and sitemap seeding |
| `static` | HTTP only | raw HTML + assets, no JavaScript, fastest and smallest |

### Useful flags

| flag | effect |
|---|---|
| `--wait-for SELECTOR` | wait for app content before capturing |
| `--scroll-pause MS` | slower auto-scroll for lazy-loading galleries |
| `--max-bytes N` | per-file size cap |
| `--concurrency N` | parallel asset downloads (static mode) |
| `--include` / `--exclude REGEX` | crawl scope filters |
| `--user-agent` | override the browser identity (default is a desktop Chrome string, which WAFs allow) |
| `--cross-domain` | follow other hosts (CDNs are still saved either way) |
| `--no-robots` | ignore robots.txt |
| `--keep-tracking` | keep `utm_*` in local filenames |
| `--no-media` | save stream manifests instead of remuxing |
| `--warc` (default on) | WARC 1.1 archive |
| `--zip` | zip the finished folder |
| `--resume` | fill gaps left by an interrupted run |
| `--dry-run` | list what would be fetched |

Full list: `sitegrab grab --help`.

## Output layout

```
example.com-20260101-120000/
  index.html                  entry point
  ...                         the mirrored tree, rewritten to relative links
  _snapshot/raw/              post-JS HTML source
  _snapshot/screenshot.png    full-page render
  _snapshot/page.mhtml        single-file snapshot
  _snapshot/computed-styles.json
  _report/report.md           failures and fidelity notes
  _report/manifest.json       every file, hash, content type
  archive.warc.gz             replayable archive
```

## Preview and verify

`sitegrab serve FOLDER` serves with correct MIME types and `Accept-Ranges`, so video seeks
work. `sitegrab verify FOLDER` re-hashes every file against `_report/manifest.json`.
Use `--strict` in scripts to also fail on missing files.

## Limits worth knowing

- Pages that require login need `--cookie` (or `--cookie-file`); some sites still block
  automated clients. `--user-agent` helps with the stubborn ones.
- Bot-protected sites (Cloudflare challenges) may need a headed run: `SITEGRAB_HEADED=1`.
- Content behind a paywall or an API call that checks `Origin` may render empty.
- Video hidden behind MSE (`blob:`) is saved from the manifest in the network log when one is
  visible; a fully obfuscated player may only yield the poster.
- Chrome's MHTML is Chromium-only; the rewritten `index.html` is the portable copy.
- Sites behind aggressive bot protection (Cloudflare "under attack" mode) answer 403 to bursts
  of asset requests. Those files are queued and retried at the end of the run; if some still
  fail, add `--delay 0.3` and re-run with `--resume`.

## Development

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,render]"
pytest
ruff check .
```

Architecture: `urlmap` decides paths, `browser` captures, `store` writes, `rewrite` fixes
links, `grab` sequences it, `manifest` records it. Every stage is importable on its own.
See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the save order and failure policy, and
[docs/PUBLISHING.md](docs/PUBLISHING.md) to put a fork on GitHub.

## Legal

Grabbing a site does not transfer copyright. Check the site's terms before republishing,
and keep `robots.txt` on unless you have a reason not to.

## License

MIT. See [LICENSE](LICENSE).
