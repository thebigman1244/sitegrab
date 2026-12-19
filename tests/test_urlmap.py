from __future__ import annotations

import pytest

from sitegrab.urlmap import UrlMap, normalize, strip_tracking


@pytest.fixture()
def mapper(tmp_path):
    return UrlMap(tmp_path, "https://example.com/blog/post")


def test_root_and_trailing_slash(mapper):
    assert mapper.register("https://example.com/").as_posix().endswith("index.html")
    assert mapper.register("https://example.com/docs/").as_posix().endswith("docs/index.html")


def test_extension_follows_content_type(mapper):
    path = mapper.register("https://example.com/style.php", "text/css")
    assert path.suffix == ".css"
    path = mapper.register("https://example.com/page", "text/html")
    assert path.name.endswith(".html")


def test_query_does_not_collide(mapper):
    first = mapper.register("https://example.com/list?page=1")
    second = mapper.register("https://example.com/list?page=2")
    assert first != second


def test_same_url_is_stable(mapper):
    assert mapper.register("https://example.com/a.js", "text/javascript") == mapper.register(
        "https://example.com/a.js", "text/javascript"
    )


def test_external_host_gets_own_tree(mapper):
    path = mapper.register("https://cdn.example.net/lib/a.js", "text/javascript")
    assert "_external/cdn.example.net/lib/a.js" in path.as_posix()


def test_relative_uses_posix_separators(mapper):
    mapper.register("https://example.com/img/a.png", "image/png")
    mapper.register("https://example.com/index.html", "text/html")
    assert mapper.relative("index.html", "https://example.com/img/a.png") == "img/a.png"


def test_fragment_and_query_survive(mapper):
    mapper.register("https://example.com/docs/", "text/html")
    mapper.register("https://example.com/index.html", "text/html")
    assert mapper.resolve("index.html", "/docs/#install") == "docs/index.html#install"


def test_unarchived_stays_absolute(mapper):
    assert mapper.resolve("index.html", "https://other.test/x.css") == "https://other.test/x.css"


def test_data_and_special_refs_untouched(mapper):
    for ref in ("data:image/png;base64,AAA", "mailto:a@b.c", "#top", "javascript:void(0)"):
        assert mapper.resolve("index.html", ref) == ref


def test_long_names_are_shortened(mapper):
    url = "https://example.com/" + "a" * 300 + ".jpg"
    name = mapper.register(url, "image/jpeg").name
    assert len(name) <= 95


def test_windows_reserved_names(mapper):
    name = mapper.register("https://example.com/CON", "text/plain").name
    assert name.startswith("_")


def test_collision_gets_hash(mapper):
    first = mapper.register("https://example.com/a/b", "text/html")
    second = mapper.register("https://example.com/a%2Fb", "text/html")
    assert first != second


def test_tracking_stripped():
    assert strip_tracking("https://e.com/a?utm_source=x&id=2") == "https://e.com/a?id=2"
    assert normalize("HTTPS://E.com:443/a#frag") == "https://e.com/a"


def test_relative_ref_is_normalised_against_file(mapper):
    mapper.register("https://example.com/docs/a.html", "text/html")
    local = "docs/a.html"
    assert mapper.resolve(local, "../img/x.png") == "../img/x.png"
    assert mapper.resolve(local, "./b.html") == "b.html"
    assert mapper.resolve("index.html", "sub/../a.png") == "a.png"


def test_dot_segments_collapse(mapper):
    assert mapper.register("https://example.com/a/../b.html", "text/html").name == "b.html"


def test_encoded_slash_becomes_directory(mapper):
    path = mapper.register("https://example.com/img%2Fx.png", "image/png")
    assert path.as_posix().endswith("img/x.png")
