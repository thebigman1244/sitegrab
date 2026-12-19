# SiteGrab

[![CI](https://github.com/thebigman1244/sitegrab/actions/workflows/ci.yml/badge.svg)](https://github.com/thebigman1244/sitegrab/actions/workflows/ci.yml)
[![CodeQL](https://github.com/thebigman1244/sitegrab/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/thebigman1244/sitegrab/actions/workflows/codeql.yml)
[![ClamAV](https://github.com/thebigman1244/sitegrab/actions/workflows/malware.yml/badge.svg?branch=main)](https://github.com/thebigman1244/sitegrab/actions/workflows/malware.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/thebigman1244/sitegrab/badge)](https://scorecard.dev/viewer/?uri=github.com/thebigman1244/sitegrab)

Save a rendered web page for offline viewing or follow links to archive a site.
SiteGrab runs JavaScript in Chromium before saving the page. Features like login and search may still need the original server.

- **Simple** — Launch SiteGrab, paste a URL and press Enter to save one page.
- **Advanced** — Run `sitegrab example.com --mode site --depth 2 --max-pages 20` to customize a capture.

## Windows setup

Install [Python for Windows](https://www.python.org/downloads/windows/) if needed. Python 3.12 works well. Select **Add Python to PATH** if offered. Then choose **one** of the two methods below.

### Option 1. Clone with Git

1. Install [Git for Windows](https://git-scm.com/download/win) if needed.
2. Open the folder where you want to keep SiteGrab in File Explorer. Type `powershell` in the address bar and press Enter.
3. Copy and run each line below in order. The first command downloads the project into a new folder named `sitegrab`. The second opens that folder in PowerShell.

```powershell
git clone https://github.com/thebigman1244/sitegrab.git
cd sitegrab
.\Setup.bat
```

4. Wait for **Setup complete**, then press any key. Run the following command in the same window.

```powershell
.\SiteGrab.bat
```

5. Type `example.com` or paste your own URL and press Enter. Next time, just double-click **SiteGrab.bat** in the sitegrab folder.

### Option 2. Download a ZIP without Git

1. [Download SiteGrab as a ZIP](https://github.com/thebigman1244/sitegrab/archive/refs/heads/main.zip) or choose **Code → Download ZIP** on GitHub.
2. Right-click the ZIP, choose **Extract All** and open the extracted folder containing `Setup.bat`.
3. Double-click **Setup.bat** once. Leave it open while it installs the Python packages and Chromium. Wait for **Setup complete**.
4. Double-click **SiteGrab.bat**, paste a URL and press Enter. Next time, repeat only this step.

If Windows hides extensions, look for **Setup** and **SiteGrab** with type **Windows Batch File**.

## macOS and Linux setup

1. Install Python 3.12 and Git if needed. Check with `python3 --version` and `git --version`. Debian and Ubuntu may also need `python3-venv`.
2. Open Terminal in the directory where you want to keep SiteGrab. Run each line in order. The first line clones (downloads) the project and the second enters its folder.

```sh
git clone https://github.com/thebigman1244/sitegrab.git
cd sitegrab
bash scripts/install.sh
. .venv/bin/activate
sitegrab
```

3. Paste a website address and press Enter. In a new terminal, return to the sitegrab folder and repeat the last two commands.

If Chromium reports missing system libraries on Linux, run `python -m playwright install-deps chromium` with the environment active. This may require administrator privileges.

## Find your saved page

The prompt accepts `example.com` or a full URL. Press Enter without typing anything to cancel.
Look under the displayed save location for a new folder like `example.com-20260101-120000`.
Open **index.html** inside it. If the page needs JavaScript to load data, use the local preview server below.

## Advanced usage

On Windows, open the folder containing SiteGrab.bat in File Explorer, type `powershell` in the address bar and press Enter.
Use `.\SiteGrab.bat` instead of `sitegrab` in the examples. For instance, try `.\SiteGrab.bat example.com --out ./copy`.

```sh
# Save one page to a folder named copy
sitegrab example.com --out ./copy

# Check the saved files and preview them locally. Press Ctrl+C to stop.
sitegrab verify ./copy
sitegrab serve ./copy --open

# Follow links up to two levels deep, saving at most 20 pages
sitegrab https://example.com/docs --mode site --depth 2 --max-pages 20

# Include a PDF
sitegrab example.com --pdf

# Check your installation or see all capture flags
sitegrab doctor
sitegrab grab --help
```

Quote URLs containing shell characters such as `&`. Both `sitegrab URL` and `sitegrab grab URL` skip the prompt.

### Troubleshooting

- **Python missing** — Install Python, reopen the terminal and rerun setup.
- **Chromium missing** — Rerun setup while connected to the internet. To save raw HTML without JavaScript, try `sitegrab example.com --mode static`.
- **FFmpeg missing** — Ordinary pages still work. For HLS or DASH video, install FFmpeg with `winget install Gyan.FFmpeg` on Windows, `brew install ffmpeg` on macOS or your Linux package manager. Restart the terminal afterward.
- **Missing assets** — Check the saved folder's `_report` directory. Retry with the same URL and output path plus `--resume`.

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
