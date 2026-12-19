# Changelog

## 1.0.0

First release.

- Rendered capture of the post-JavaScript DOM through headless Chromium, with lazy-image
  autoscroll, consent dismissal, and declarative shadow DOM freezing.
- Asset recovery from the network log: stylesheets, fonts, `srcset` variants, CSS `url()`,
  `@import`, posters and media fragments.
- HLS/DASH remux to mp4 with ffmpeg, segment reuse, and a yt-dlp fallback for player pages.
- Relative-link rewriting for HTML, CSS, SVG, inline styles, `srcset`, `srcdoc`, meta refresh
  and JS string literals; SRI and CORS attributes dropped so local copies load.
- Whole-site crawling with depth, page cap, sitemap seeding, include/exclude regexes and
  robots.txt.
- Output bundle: rewritten page, raw post-JS snapshot, screenshot, MHTML, optional computed
  styles and PDF, hashed manifest, failure report, WARC 1.1 archive.
- Preview server with correct MIME types and byte ranges; `verify` re-hashes a grab;
  `--resume` fills gaps.
