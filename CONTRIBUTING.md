# Contributing

## Setup

```sh
git clone https://github.com/thebigman1244/sitegrab && cd sitegrab
python3 -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev,render]"
python -m playwright install chromium
pytest
```

## Before opening a pull request

- `pytest` passes and `ruff check .` is clean.
- New behaviour has a test that fails without the change.
- Browser-dependent changes also run `python tests/render_smoke.py`.
- Manually grab one real site and confirm the output opens (see `sitegrab serve`).

## Where things live

| path | role |
|---|---|
| `sitegrab/urlmap.py` | URL to path mapping, collision and Windows-safety rules |
| `sitegrab/browser.py` | Chromium capture: DOM, shadow DOM, assets, media |
| `sitegrab/rewrite.py` | HTML/CSS/JS reference rewriting |
| `sitegrab/grab.py` | crawl order, retries, post-processing |
| `sitegrab/store.py` | writes and hashes every saved file |
| `sitegrab/server.py` | preview server with range support |
| `sitegrab/warc.py` | archive format output |

## Style

Plain stdlib where it is enough, type hints on public functions, comments only where the
reason is not obvious from the code. Keep new options out of the default path; default grabs
should stay useful on an ordinary site.

## Commit messages

`area: what changed` — for example `rewrite: keep fragments on localised links`. Explain
the reason in the body when it is not obvious.

## Reporting a bug

Include: OS, Python version, the command, the URL (if public), and the tail of `-vv` output.
Trim cookies before pasting.
