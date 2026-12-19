from __future__ import annotations

from pathlib import Path

from sitegrab.platform import sanitize_segment, shorten_path
from sitegrab.urlmap import UrlMap


def test_illegal_characters_replaced():
    assert sanitize_segment('a<b>c:d"e|f?g*h') == "a_b_c_d_e_f_g_h"


def test_reserved_names_prefixed():
    assert sanitize_segment("CON") == "_CON"
    assert sanitize_segment("lpt9.txt") == "_lpt9.txt"


def test_trailing_dots_and_spaces_stripped():
    assert sanitize_segment("name.  ") == "name"
    assert sanitize_segment("..") == "_"


def test_unicode_is_folded():
    assert sanitize_segment("café") == "cafe"


def test_long_component_is_trimmed_with_hash():
    name = sanitize_segment("x" * 200 + ".jpg")
    assert len(name) <= 90
    assert name.endswith(".jpg")


def test_shorten_path_respects_limit():
    deep = Path("/tmp") / ("d" * 40) / ("e" * 40) / ("f" * 40) / "file.txt"
    assert len(str(shorten_path(deep, limit=90))) <= 90
    real = Path("/tmp") / ("d" * 120) / ("e" * 120) / "file.txt"
    assert len(str(shorten_path(real, limit=230))) <= 230


def test_windows_drive_path_is_understood():
    mapper = UrlMap(Path("C:/work/out"), "https://example.com/")
    mapper.register("https://example.com/style.css", "text/css")
    assert mapper.resolve("C:/work/out/sub/index.html", "/style.css") == "../style.css"
