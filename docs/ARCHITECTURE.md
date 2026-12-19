# Architecture

```
URL ──► Renderer (Chromium) ──► Capture ──► Store ──► rewrite pass ──► bundle
              │                    │
              │                    ├─ resources from the network log
              │                    └─ media manifests
              └─ post-JS DOM, shadow DOM, screenshots
```

## Modules and why they are separate

| module | responsibility |
|---|---|
| `platform.py` | the only place that knows the OS: Chrome paths, `open`, reserved names, path length |
| `urlmap.py` | URL to file path: deterministic, collision-free, legal on Windows |
| `browser.py` | capture only: navigation, settling, DOM freezing, resource recovery |
| `rewrite.py` | reference rewriting only: HTML, CSS, SVG, JS, `srcdoc`, meta refresh |
| `store.py` | write bytes, hash them, enforce budgets |
| `grab.py` | sequencing: crawl order, workers, throttled retries, post-processing |
| `manifest.py` | record keeping: manifest, report, output README |
| `warc.py` | archival copy of every response |
| `server.py` | offline viewing with correct types and ranges |

`urlmap` and `rewrite` are pure functions over data, which is what makes them testable
without a browser or a network.

## Save order

1. The page is captured whole in memory: DOM, shadow roots as declarative templates,
   screenshots, MHTML, and every response the page itself made.
2. Resources are written first as captured. Throttled responses are deferred, not dropped.
3. Only after every path is registered does the rewrite pass run, so links can be resolved
   relative to files that exist.
4. Manifest, report and WARC are written last, with hashes of the rewritten files.

Rewriting after downloading is the key decision: rewriting during download cannot know the
final path of an asset that has not been saved yet.

## Path rules

`sanitize_segment` keeps one component legal everywhere: ASCII folding, illegal character
replacement, Windows device names prefixed, length budgeted with a hash tail, and the whole
path checked against the Windows limit. Two URLs that would land on the same path get a hash
suffix from the URL rather than an incrementing counter, so two grabs of the same site agree.

## Failure policy

One asset never kills a run. Failures are collected with a reason and summarised in
`_report/report.md`. Only the entry page failing aborts.

## What is intentionally not here

- No proxy or MITM: TLS is whatever the local Chromium trusts.
- No site-specific extractors in the core; that is what `yt-dlp` is for.
- No database. A grab is a folder you can copy.
