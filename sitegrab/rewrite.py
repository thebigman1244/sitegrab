"""Rewrite saved documents so every reference points at the local copy."""

from __future__ import annotations

import re
from typing import Callable
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment, Doctype, NavigableString, Tag

from .urlmap import collapse

Resolver = Callable[[str, str, str], str]

URL_ATTRS = {
    "href", "src", "poster", "action", "formaction", "cite", "longdesc",
    "data", "data-src", "data-original", "data-lazy-src", "data-bg",
    "data-background", "data-background-image", "data-poster", "data-video",
    "data-thumb", "data-image", "xlink:href",
}
SRCSET_ATTRS = {"srcset", "data-srcset", "imagesrcset"}
META_URL_PROPS = {"og:image", "og:video", "og:video:url", "og:audio", "twitter:image", "twitter:player"}

# SRI digests and CORS headers are computed for the origin server, so a local
# copy breaks both if they are left in place.
DROP_ATTRS = {"integrity", "crossorigin", "nonce", "referrerpolicy"}

CSS_URL = re.compile(r"""url\(\s*(?P<q>['"]?)(?P<url>[^'")]+)(?P=q)\s*\)""", re.IGNORECASE)
CSS_IMPORT_STRING = re.compile(r"""@import\s+(?P<q>['"])(?P<url>[^'"]+)(?P=q)""", re.IGNORECASE)
JS_STRING_URL = re.compile(r"""(?P<q>["'`])(?P<url>(?:https?:)?//[^"'`\s\\<>]{3,}?)(?P=q)""")
JS_ESCAPED = re.compile(r"\\/")


def rewrite_css(text: str, base_page: str, resolve: Resolver) -> str:
    """Point url() and @import at local files. Keeps data: URIs untouched."""

    def url_sub(match: re.Match[str]) -> str:
        quote = match.group("q") or ""
        target = resolve(base_page, match.group("url").strip(), "css")
        return f"url({quote}{target}{quote})"

    def import_sub(match: re.Match[str]) -> str:
        quote = match.group("q")
        target = resolve(base_page, match.group("url").strip(), "css")
        return f"@import {quote}{target}{quote}"

    text = CSS_IMPORT_STRING.sub(import_sub, text)
    return CSS_URL.sub(url_sub, text)


def rewrite_srcset(value: str, base_page: str, resolve: Resolver) -> str:
    out = []
    for url, descriptor in split_srcset(value):
        rewritten = resolve(base_page, url, "asset")
        out.append(f"{rewritten} {descriptor}".strip())
    return ", ".join(out)


def split_srcset(value: str) -> list[tuple[str, str]]:
    """Candidate URL plus descriptor. data: URIs are kept whole."""
    candidates: list[tuple[str, str]] = []
    for chunk in re.split(r",\s+(?=[^\s,]+)", value.strip()):
        url, _, descriptor = chunk.strip().partition(" ")
        if url:
            candidates.append((url, descriptor.strip()))
    return candidates


def rewrite_meta_refresh(value: str, base_page: str, resolve: Resolver) -> str:
    match = re.match(r"^(?P<delay>[\d.]*)\s*;\s*url\s*=\s*(?P<url>.+)$", value, re.IGNORECASE)
    if not match:
        return value
    url = match.group("url").strip().strip("'\"")
    return f"{match.group('delay')}; url={resolve(base_page, url, 'link')}"


def rewrite_js(text: str, resolve: Resolver, base_page: str = "") -> str:
    """Rewrite absolute URL string literals that now exist locally."""

    def sub(match: re.Match[str]) -> str:
        raw = JS_ESCAPED.sub("/", match.group("url"))
        rewritten = resolve(base_page, raw, "asset")
        if rewritten == raw:
            return match.group(0)
        quote = match.group("q")
        return f"{quote}{rewritten}{quote}"

    return JS_STRING_URL.sub(sub, text)


def rewrite_document(html: str, base_page: str, resolve: Resolver, page_dir: str = "") -> str:
    """Rewrite a full HTML document. ``page_dir`` is where the file will live."""
    had_doctype = _had_doctype(html)
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.find_all(string=lambda text: isinstance(text, Doctype)):
        node.extract()
    base_href = None
    base_tag = soup.find("base", href=True)
    if base_tag:
        base_href = urljoin(base_page, base_tag["href"])

    def resolver(base: str, ref: str, kind: str = "link") -> str:
        if base_href:
            ref = urljoin(base_href, ref)
        return resolve(page_dir or base_page, ref, kind)

    for node in soup.find_all(True):
        for attr in list(node.attrs):
            value = node.attrs[attr]
            if isinstance(value, list):
                value = " ".join(str(v) for v in value)
            if not isinstance(value, str):
                continue

            if attr in SRCSET_ATTRS:
                node.attrs[attr] = rewrite_srcset(value, page_dir or base_page, resolver)
            elif attr in URL_ATTRS:
                node.attrs[attr] = resolver(base_page, value, "asset" if attr in {"src", "poster", "data-src"} else "link")
            elif attr == "style":
                node.attrs[attr] = rewrite_css(value, page_dir or base_page, resolver)
            elif attr == "content" and node.name == "meta":
                prop = str(node.get("property") or node.get("name") or "").lower()
                if prop in META_URL_PROPS:
                    node.attrs[attr] = resolver(base_page, value, "asset")
                elif (node.get("http-equiv") or "").lower() == "refresh":
                    node.attrs[attr] = rewrite_meta_refresh(value, page_dir or base_page, resolver)
            elif attr == "srcdoc" and node.name == "iframe":
                node.attrs[attr] = rewrite_document(value, page_dir or base_page, resolver, page_dir)

            if attr in DROP_ATTRS:
                del node.attrs[attr]

        if node.name in ("script", "style") and node.string is not None:
            if node.name == "style":
                node.string.replace_with(NavigableString(rewrite_css(str(node.string), page_dir or base_page, resolver)))
            elif (node.get("type") or "text/javascript").lower() in {
                "text/javascript", "module", "application/javascript", "application/json",
                "application/ld+json", "",
            }:
                node.string.replace_with(NavigableString(rewrite_js(str(node.string), resolver, page_dir or base_page)))

        if node.name == "noscript":
            inner = "".join(str(c) for c in node.contents)
            if "<" in inner:
                rebuilt = rewrite_document(inner, page_dir or base_page, resolver, page_dir)
                node.clear()
                node.append(NavigableString(rebuilt))

    if base_tag:
        base_tag.decompose()

    doctype = "<!DOCTYPE html>\n" if had_doctype else ""
    return doctype + str(soup)


def _had_doctype(html: str) -> bool:
    return bool(re.match(r"\s*<!doctype", html, re.IGNORECASE))


def rewrite_svg(text: str, base_page: str, resolve: Resolver) -> str:
    soup = BeautifulSoup(text, "html.parser")
    for node in soup.find_all(True):
        for attr in ("href", "xlink:href"):
            if node.get(attr):
                node[attr] = resolve(base_page, str(node[attr]), "asset")
        if node.get("style"):
            node["style"] = rewrite_css(str(node["style"]), base_page, resolve)
    return str(soup)


def rewrite_file(path, url: str, resolve: Resolver) -> bool:
    """Rewrite one saved text file in place. Returns True when content changed."""
    from .urlmap import is_text_type

    suffix = path.suffix.lower()
    content_type = _type_for_suffix(suffix)
    if not is_text_type(content_type):
        return False
    try:
        text = path.read_text("utf-8", errors="replace")
    except OSError:
        return False

    page_dir = path.as_posix()
    if suffix in (".html", ".htm"):
        updated = rewrite_document(text, url, resolve, page_dir)
    elif suffix in (".css",):
        updated = rewrite_css(text, url, resolve)
    elif suffix in (".js", ".mjs"):
        updated = rewrite_js(text, resolve, url)
    elif suffix == ".svg":
        updated = rewrite_svg(text, url, resolve)
    elif suffix in (".xml", ".json", ".webmanifest", ".txt"):
        updated = rewrite_js(text, resolve, url)
    else:
        return False

    if updated != text:
        with path.open("w", encoding="utf-8", newline="") as fh:
            fh.write(updated)
        return True
    return False


def _type_for_suffix(suffix: str) -> str:
    return {
        ".html": "text/html",
        ".htm": "text/html",
        ".css": "text/css",
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".svg": "image/svg+xml",
        ".json": "application/json",
        ".xml": "application/xml",
        ".webmanifest": "application/manifest+json",
        ".txt": "text/plain",
    }.get(suffix, "application/octet-stream")


JS_IMPORT = re.compile(r"""(?:from\s*|import\s*\(\s*)(?P<q>['"])(?P<url>[^'"\s]+)(?P=q)""")


def nested_refs(text: str) -> set[str]:
    """Asset references inside CSS, SVG and JS files (not HTML)."""
    found = {m.group("url").strip() for m in CSS_URL.finditer(text)}
    found |= {m.group("url").strip() for m in CSS_IMPORT_STRING.finditer(text)}
    found |= {m.group("url").strip() for m in JS_IMPORT.finditer(text)}
    return {ref for ref in found if ref and not ref.startswith(("data:", "#", "blob:"))}


def document_refs(html: str) -> set[str]:
    """Every reference a document points at, relative or absolute."""
    found: set[str] = set()
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.find_all(True):
        for attr in URL_ATTRS | SRCSET_ATTRS:
            value = node.get(attr)
            if not value:
                continue
            parts = str(value).split(",") if attr in SRCSET_ATTRS else [str(value)]
            for part in parts:
                ref = part.strip().split(" ")[0]
                if ref:
                    found.add(ref)
        if node.get("style"):
            found.update(m.group("url").strip() for m in CSS_URL.finditer(str(node["style"])))
        if node.name == "style" and node.string:
            found.update(m.group("url").strip() for m in CSS_URL.finditer(str(node.string)))
        if node.name == "meta" and (node.get("http-equiv") or "").lower() == "refresh":
            match = re.search(r"url\s*=\s*(?P<url>.+)$", str(node.get("content") or ""), re.IGNORECASE)
            if match:
                found.add(match.group("url").strip().strip("'\""))
    return found


def absolute_refs(html: str) -> set[str]:
    """Only the absolute http(s) references in a document."""
    return {ref for ref in document_refs(html) if ref.startswith(("http://", "https://", "//"))}


def strip_comments(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.find_all(string=lambda n: isinstance(n, Comment)):
        node.extract()
    return str(soup)


__all__ = [
    "absolute_refs", "collapse", "document_refs", "rewrite_css", "rewrite_document",
    "rewrite_file", "rewrite_js", "rewrite_srcset", "strip_comments",
]

_ = (Tag, Doctype, urljoin, urlsplit)
