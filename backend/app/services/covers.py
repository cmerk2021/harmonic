"""Playlist cover art: LLM-written SVG (sanitized + rasterized), image models, or a local fallback."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import random
import re
import textwrap
import uuid
from pathlib import Path
from typing import Any, Optional
from xml.etree import ElementTree as ET

from defusedxml import ElementTree as SafeET

from ..config import config
from .llm import LLMSettings, OpenAIBackend

log = logging.getLogger(__name__)

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ALLOWED_TAGS = {
    "svg", "g", "defs", "title", "desc", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan",
    "textPath", "linearGradient", "radialGradient", "stop", "clipPath", "mask", "pattern", "filter", "use", "symbol",
    "feGaussianBlur", "feOffset", "feBlend", "feColorMatrix", "feMerge", "feMergeNode", "feFlood", "feComposite",
    "feTurbulence", "feDisplacementMap", "feDropShadow", "style",
}


class SvgError(ValueError):
    pass


def _local(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def extract_svg(text: str) -> str:
    m = re.search(r"<svg[\s\S]*?</svg>", text or "", re.I)
    if not m:
        raise SvgError("No <svg> element found")
    return m.group(0)


def sanitize_svg(svg: str) -> str:
    """Strip scripts, foreignObject, event handlers, external references. Raises SvgError if not valid XML."""
    if re.search(r"<!DOCTYPE|<!ENTITY", svg, re.I):
        raise SvgError("DOCTYPE/ENTITY not allowed")
    try:
        root = SafeET.fromstring(svg)
    except Exception as exc:  # noqa: BLE001
        raise SvgError(f"SVG is not valid XML: {exc}") from exc
    if _local(root.tag) != "svg":
        raise SvgError("Root element must be <svg>")

    def clean(el: ET.Element) -> None:
        for child in list(el):
            if not isinstance(child.tag, str) or _local(child.tag) not in ALLOWED_TAGS:
                el.remove(child)
                continue
            clean(child)
        for attr in list(el.attrib):
            name = _local(attr).lower()
            val = el.attrib[attr]
            if name.startswith("on"):
                del el.attrib[attr]
            elif name == "href":
                if not val.strip().startswith("#"):
                    del el.attrib[attr]
            elif re.search(r"url\(\s*['\"]?\s*(?!#)", val, re.I) or re.search(r"javascript:|data:|@import|expression\(", val, re.I):
                del el.attrib[attr]
        if _local(el.tag) == "style" and el.text:
            if re.search(r"@import|url\(\s*['\"]?\s*(?!#)|javascript:|expression\(", el.text, re.I):
                el.text = ""

    clean(root)
    root.set("viewBox", root.get("viewBox") or "0 0 1000 1000")
    root.set("width", "1000")
    root.set("height", "1000")
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    out = ET.tostring(root, encoding="unicode")
    if "xmlns=" not in out.split(">", 1)[0]:
        out = out.replace("<svg", f'<svg xmlns="{SVG_NS}"', 1)
    return out


def rasterize(svg: str, size: int = 1000) -> bytes:
    import cairosvg

    # External references were already stripped by sanitize_svg; unsafe=False also blocks entities/files.
    png = cairosvg.svg2png(bytestring=svg.encode(), output_width=size, output_height=size, unsafe=False)
    return png


def fallback_cover(title: str, seed: str = "", moods: Optional[list[str]] = None) -> bytes:
    """Deterministic gradient + title cover drawn with Pillow."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    h = hashlib.sha256((seed or title).encode()).digest()
    def col(o: int) -> tuple[int, int, int]:
        return (60 + h[o] % 160, 40 + h[o + 1] % 170, 80 + h[o + 2] % 170)
    c1, c2, c3 = col(0), col(3), col(6)
    size = 1000
    img = Image.new("RGB", (size, size), c1)
    px = img.load()
    for y in range(size):
        for x in range(0, size, 2):
            t = (x + y) / (2 * size)
            r = int(c1[0] * (1 - t) + c2[0] * t)
            g = int(c1[1] * (1 - t) + c2[1] * t)
            b = int(c1[2] * (1 - t) + c2[2] * t)
            px[x, y] = (r, g, b)
            if x + 1 < size:
                px[x + 1, y] = (r, g, b)
    overlay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    for i in range(4):
        cx, cy, rad = 150 + h[9 + i] * 3 % 700, 150 + h[13 + i] * 3 % 700, 120 + h[17 + i] % 260
        d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(*c3, 90))
    overlay = overlay.filter(ImageFilter.GaussianBlur(40))
    img = Image.alpha_composite(img.convert("RGBA"), overlay)
    d = ImageDraw.Draw(img)
    font = None
    for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(f, 92)
            small = ImageFont.truetype(f, 34)
            break
        except OSError:
            continue
    if font is None:
        font = small = ImageFont.load_default()
    lines = textwrap.wrap(title or "Harmonic", 14)[:4]
    y = 1000 - 120 - len(lines) * 104
    for ln in lines:
        d.text((80, y), ln, font=font, fill=(255, 255, 255, 240))
        y += 104
    d.text((82, 80), "HARMONIC", font=small, fill=(255, 255, 255, 180))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    return buf.getvalue()


# --- Creative direction (adapted from mankidev/antialgorithm) -------------------------------------------------
# A random seed picks a starting point per axis so the model can't fall back on its average answer; recent picks
# are remembered so consecutive covers don't look alike. The model must name the obvious default, then avoid it.
SEED_AXES: dict[str, list[str]] = {
    "method": [
        "risograph print with two misregistered inks", "woodcut / linocut with gouged white lines", "rubber-stamp and ink pad",
        "torn-paper collage", "cyanotype / photogram silhouettes", "xerox photocopy with toner streaks", "screen-printed gig poster",
        "blueprint or technical diagram", "scientific instrument readout in false color", "pixel / dot-matrix display",
        "embroidery or cross-stitch grid", "stained glass with lead lines", "chalk on slate", "sticker sheet and price labels",
        "cut-out paper shapes with cast shadows", "oscilloscope / waveform trace", "map or topographic contour lines",
        "packaging label from a fictional product", "ransom-note lettering", "single-stroke brush ink painting",
    ],
    "palette": [
        "two inks on an unbleached ground", "one saturated color plus black", "faded sun-bleached pastels", "night-time neon on near-black",
        "earth pigments only", "a mismatched pair (e.g. mustard + teal)", "monochrome with one violation", "CMYK primaries only",
        "colors taken from one specific object related to the playlist", "high-key washed-out whites and greys",
    ],
    "composition": [
        "huge crop, subject cut off by the edge", "tiny subject in a vast empty field", "strict grid broken in one place",
        "diagonal split", "concentric / radial", "stacked horizontal bands", "off-center, heavy corner", "dense pattern with one hole",
        "a single giant shape", "scattered small marks like a star chart",
    ],
    "type": [
        "title set vertically along one edge", "title huge and cropped by the canvas", "title tiny, like a catalogue number",
        "hand-drawn irregular letters built from <path>/<rect>", "title repeated and stepped across the canvas",
        "title as a stamped label, slightly rotated", "title broken into words placed by eye at different sizes",
        "title overprinted on a shape, partly hidden", "condensed all-caps, tightly stacked",
    ],
}
HISTORY_KEEP = 24  # recent seed values remembered per axis


def _history_path() -> Path:
    return config.data_dir / "cover_history.json"


def _load_history() -> dict[str, list[str]]:
    try:
        data = json.loads(_history_path().read_text())
        return {k: [str(x) for x in v] for k, v in data.items() if isinstance(v, list)}
    except Exception:  # noqa: BLE001
        return {}


def _save_history(hist: dict[str, list[str]]) -> None:
    try:
        _history_path().parent.mkdir(parents=True, exist_ok=True)
        _history_path().write_text(json.dumps({k: v[-HISTORY_KEEP:] for k, v in hist.items()}))
    except Exception:  # noqa: BLE001
        log.debug("could not save cover history", exc_info=True)


def pick_seed(rng: Optional[random.Random] = None) -> dict[str, str]:
    """Random starting point per axis, skipping values used recently; records the pick in the history file."""
    rng = rng or random.Random()
    hist = _load_history()
    seed: dict[str, str] = {}
    for axis, options in SEED_AXES.items():
        recent = set(hist.get(axis, [])[-max(1, len(options) // 2):])
        fresh = [o for o in options if o not in recent] or options
        seed[axis] = rng.choice(fresh)
        hist.setdefault(axis, []).append(seed[axis])
    _save_history(hist)
    return seed


_MOVE_RE = re.compile(r"<!--\s*default:(.*?)\|\s*move:(.*?)-->", re.I | re.S)

DIRECTION = """CREATIVE DIRECTION (follow this; it exists to avoid generic AI-looking covers):
1. Before designing, identify the obvious default cover for this playlist (the one most designers/models would make first, e.g. a
   glowing gradient with neon shapes, centered sans-serif title, vaporwave sun, a vinyl record, headphones or waveform clichés).
   Do NOT make that. Swapping it for its exact opposite doesn't count either.
2. Start from this random seed and bend it toward the playlist; drop an axis only if it truly doesn't fit:
   - method: {method}
   - palette: {palette}
   - composition: {composition}
   - type: {type}
3. Every major choice must be justified by a concrete fact about THIS playlist (its title, mood, genres, energy, or description), not by taste.
4. Avoid the "AI finish": smooth glossy gradients, soft glow, perfect symmetry, even spacing, repeating tiles, default fonts.
   Prefer marks belonging to the chosen method: misregistration, uneven ink, broken edges, grain, irregular hand-placed geometry.
   Keep these marks sparse; the title must stay legible."""

SVG_PROMPT = """Design album-cover art for a music playlist as a single SVG.
Requirements:
- Return ONLY the SVG markup: one <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000"> element.
- Begin the SVG with one comment, exactly: <!-- default: (the obvious cover you are avoiding) | move: (your main creative move and why, one sentence) -->
- Square. Include the playlist title as legible <text> (font-family sans-serif / serif / monospace as suits the method), or
  letters drawn from paths. Keep the title fully inside the canvas unless cropping it is a deliberate part of the design.
- Roughness/texture via allowed filters (feTurbulence + feDisplacementMap for wobbly edges, feColorMatrix for grain) and irregular hand-placed paths.
- No external resources, no images, no <script>, no <foreignObject>, no event handlers, no CSS @import.

{direction}

Playlist title: {name}
Description: {description}
Dominant moods: {moods}
Dominant genres: {genres}
Average energy (0-1): {energy}"""

IMAGE_PROMPT_REQUEST = """Write a single vivid prompt (max 90 words) for an image model to create square album art for this playlist.
No text or lettering, no people's faces. Reply with only the prompt.

{direction}
Translate the direction into concrete visual instructions for the image model (material, lighting, crop, imperfections). Avoid generic
phrases such as "vibrant", "ethereal", "neon glow", "digital art", "abstract shapes", "gradient".

"""


async def generate_cover(settings: dict[str, Any], *, name: str, description: str, moods: list[str], genres: list[str], energy: Optional[float]) -> tuple[bytes, str]:
    """Return (png_bytes, method) where method is svg|image|fallback."""
    seed = f"{name}|{description}"
    try:
        backend = OpenAIBackend(LLMSettings.from_settings(settings))
    except Exception:  # noqa: BLE001
        return fallback_cover(name, seed, moods), "fallback"
    ctx = {"name": name, "description": description[:400], "moods": ", ".join(moods[:6]) or "n/a",
           "genres": ", ".join(genres[:6]) or "n/a", "energy": f"{energy:.2f}" if energy is not None else "n/a"}
    direction = DIRECTION.format(**pick_seed())
    if settings.get("cover_mode") == "image":
        try:
            msg = await backend.chat([{"role": "user", "content": IMAGE_PROMPT_REQUEST.format(direction=direction) + str(ctx)}], temperature=0.8)
            prompt = (msg.get("content") or "").strip()[:900] or f"Abstract album art, {ctx['moods']}, {ctx['genres']}"
            raw = await backend.generate_image(prompt, settings.get("image_base_url") or "", settings.get("image_api_key") or "", settings.get("image_model") or "gpt-image-1")
            return _normalize_png(raw), "image"
        except Exception as exc:  # noqa: BLE001
            log.warning("image cover failed, falling back to SVG: %s", exc)
    msgs: list[dict[str, Any]] = [{"role": "user", "content": SVG_PROMPT.format(direction=direction, **ctx)}]
    for attempt in range(3):  # initial + 2 retries
        try:
            msg = await backend.chat(msgs, temperature=0.9)
            content = msg.get("content") or ""
            m = _MOVE_RE.search(content)
            if m:
                log.info("cover move: avoided=%s | move=%s", m.group(1).strip()[:120], m.group(2).strip()[:200])
            svg = sanitize_svg(extract_svg(content))
            return rasterize(svg), "svg"
        except Exception as exc:  # noqa: BLE001
            log.info("SVG cover attempt %s failed: %s", attempt + 1, exc)
            msgs = msgs[:1] + [{"role": "assistant", "content": (locals().get("content") or "")[:4000]},
                               {"role": "user", "content": f"That SVG was invalid ({exc}). Return ONLY one valid, well-formed SVG element."}]
    return fallback_cover(name, seed, moods), "fallback"


def _normalize_png(raw: bytes) -> bytes:
    from PIL import Image

    img = Image.open(io.BytesIO(raw)).convert("RGB")
    w, h = img.size
    s = min(w, h)
    img = img.crop(((w - s) // 2, (h - s) // 2, (w + s) // 2, (h + s) // 2)).resize((1000, 1000))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def store_cover(png: bytes) -> str:
    config.covers_dir.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.png"
    (config.covers_dir / name).write_bytes(png)
    return name


def cover_path(name: str) -> Optional[Path]:
    if not re.fullmatch(r"[0-9a-f]{32}\.png", name or ""):
        return None
    p = config.covers_dir / name
    return p if p.exists() else None
