import pytest

from app.services.covers import SvgError, extract_svg, fallback_cover, rasterize, sanitize_svg

EVIL = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1000 1000" onload="alert(1)">
<script>alert(1)</script>
<foreignObject><div>x</div></foreignObject>
<image href="http://evil/x.png" width="10" height="10"/>
<rect width="1000" height="1000" fill="url(#g)" onclick="x()"/>
<rect width="10" height="10" fill="url(http://evil/a)"/>
<use xlink:href="http://evil/#a"/>
<a href="javascript:alert(1)"><text x="10" y="10">hi</text></a>
<defs><linearGradient id="g"><stop offset="0" stop-color="#f00"/></linearGradient></defs>
<style>@import url(http://evil/x.css); rect{fill:red}</style>
<text x="100" y="500" font-size="80">My Mix</text></svg>"""


def test_sanitize_strips_dangerous():
    out = sanitize_svg(EVIL)
    low = out.lower()
    for bad in ("script", "foreignobject", "onload", "onclick", "http://evil", "javascript:", "@import", "<image"):
        assert bad not in low, bad
    assert "url(#g)" in out
    assert "My Mix" in out


def test_invalid_xml_raises():
    with pytest.raises(SvgError):
        sanitize_svg("<svg><rect></svg>")
    with pytest.raises(SvgError):
        sanitize_svg('<!DOCTYPE x [<!ENTITY a "b">]><svg/>')
    with pytest.raises(SvgError):
        sanitize_svg("<html/>")


def test_extract_from_chatty_output():
    assert extract_svg("Here you go:\n```svg\n<svg viewBox='0 0 1 1'></svg>\n```").startswith("<svg")
    with pytest.raises(SvgError):
        extract_svg("no svg here")


def test_rasterize_and_fallback():
    png = rasterize(sanitize_svg(EVIL))
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    from PIL import Image
    import io
    assert Image.open(io.BytesIO(png)).size == (1000, 1000)
    fb = fallback_cover("Late Night Drive")
    assert Image.open(io.BytesIO(fb)).size == (1000, 1000)
    assert fb == fallback_cover("Late Night Drive")  # deterministic


def test_pick_seed_avoids_recent(tmp_path, monkeypatch):
    import random

    from app.config import config
    from app.services import covers

    monkeypatch.setattr(config, "data_dir", tmp_path)
    seen = [covers.pick_seed(random.Random(i))["method"] for i in range(covers.HISTORY_KEEP)]
    half = len(covers.SEED_AXES["method"]) // 2
    for i in range(half, len(seen)):
        assert seen[i] not in seen[i - half:i]
    assert set(covers.pick_seed()) == set(covers.SEED_AXES)


def test_move_comment_survives_sanitize():
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><!-- default: neon | move: stamp --><text>x</text></svg>'
    assert "<text" in sanitize_svg(svg)
