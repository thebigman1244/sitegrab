from __future__ import annotations

import pytest

from sitegrab.grab import classify
from sitegrab.rewrite import (
    absolute_refs,
    document_refs,
    rewrite_css,
    rewrite_document,
    rewrite_file,
    rewrite_js,
    rewrite_srcset,
    split_srcset,
)


def table(mapping):
    def resolve(base, ref, kind="link"):
        return mapping.get(ref, ref)

    return resolve


def test_html_links_points_local():
    mapping = {
        "https://e.com/a.png": "a.png",
        "https://e.com/s.css": "s.css",
        "https://e.com/next": "next.html",
    }
    html = """<!DOCTYPE html><html><head><link rel="stylesheet" href="https://e.com/s.css"
        integrity="sha384-x" crossorigin="anonymous"></head>
        <body><a href="https://e.com/next">n</a><img src="https://e.com/a.png" srcset="https://e.com/a.png 1x"></body></html>"""
    out = rewrite_document(html, "https://e.com/", table(mapping))
    assert 'href="s.css"' in out
    assert 'src="a.png"' in out
    assert 'href="next.html"' in out
    assert "integrity" not in out
    assert "crossorigin" not in out
    assert out.lstrip().startswith("<!DOCTYPE html>")


def test_base_tag_resolved_and_removed():
    mapping = {"https://e.com/x/a.png": "x/a.png"}
    html = '<html><head><base href="https://e.com/x/"></head><body><img src="a.png"></body></html>'
    out = rewrite_document(html, "https://e.com/", table(mapping))
    assert 'src="x/a.png"' in out
    assert "<base" not in out


def test_inline_style_and_style_block():
    mapping = {"https://e.com/bg.jpg": "bg.jpg"}
    html = '<div style="background:url(https://e.com/bg.jpg)"></div><style>@import "https://e.com/bg.jpg";</style>'
    out = rewrite_document(html, "https://e.com/", table(mapping))
    assert out.count("bg.jpg") == 2
    assert "https://e.com" not in out


def test_meta_refresh_and_og_image():
    mapping = {"https://e.com/b": "b.html", "https://e.com/p.png": "p.png"}
    html = (
        '<meta http-equiv="refresh" content="0; url=https://e.com/b">'
        '<meta property="og:image" content="https://e.com/p.png">'
    )
    out = rewrite_document(html, "https://e.com/", table(mapping))
    assert "url=b.html" in out
    assert 'content="p.png"' in out


def test_noscript_body_is_rewritten():
    mapping = {"https://e.com/a.png": "a.png"}
    html = '<noscript><img src="https://e.com/a.png"></noscript>'
    out = rewrite_document(html, "https://e.com/", table(mapping))
    assert 'src="a.png"' in out


def test_js_strings_rewritten_but_code_kept():
    mapping = {"https://e.com/a.json": "a.json"}
    code = 'fetch("https://e.com/a.json").then(r=>r.json()); const n = 1;'
    assert rewrite_js(code, table(mapping), "https://e.com/") == (
        'fetch("a.json").then(r=>r.json()); const n = 1;'
    )


def test_css_url_and_import():
    mapping = {"https://e.com/f.woff2": "fonts/f.woff2"}
    css = "@font-face{src:url(https://e.com/f.woff2)}@import 'https://e.com/f.woff2';"
    out = rewrite_css(css, "https://e.com/", table(mapping))
    assert out.count("fonts/f.woff2") == 2


def test_srcset_keeps_descriptors():
    mapping = {"https://e.com/a.png": "a.png", "https://e.com/b.png": "b.png"}
    assert rewrite_srcset("https://e.com/a.png 1x, https://e.com/b.png 2x", "https://e.com/",
                          table(mapping)) == "a.png 1x, b.png 2x"


def test_split_srcset_ignores_data_uri_commas():
    assert split_srcset("data:image/png;base64,AA,BB 1x") == [("data:image/png;base64,AA,BB", "1x")]


def test_absolute_refs_collects_attrs_and_style():
    html = '<img src="https://e.com/a.png"><div style="background:url(https://e.com/b.png)">'
    assert absolute_refs(html) == {"https://e.com/a.png", "https://e.com/b.png"}


def test_document_refs_keeps_relative_and_meta_refresh():
    html = '<a href="/login">x</a><img src="i.png"><meta http-equiv="refresh" content="0; url=next.html">'
    assert document_refs(html) == {"/login", "i.png", "next.html"}


def test_rewrite_file_skips_binary(tmp_path):
    target = tmp_path / "a.png"
    target.write_bytes(b"\x89PNG\r\n\x1a\n")
    assert rewrite_file(target, "https://e.com/a.png", table({})) is False


def test_rewrite_file_rewrites_html(tmp_path):
    target = tmp_path / "a.html"
    target.write_text('<a href="https://e.com/b.html">b</a>')
    mapping = {"https://e.com/b.html": "b.html"}
    assert rewrite_file(target, "https://e.com/a.html", table(mapping)) is True
    assert 'href="b.html"' in target.read_text()


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://e.com/a.html", "page"),
        ("https://e.com/a", "page"),
        ("https://e.com/a.jpg", "asset"),
        ("https://e.com/a.css", "asset"),
        ("ftp://e.com/a", "skip"),
    ],
)
def test_classify(url, expected):
    assert classify(url) == expected
