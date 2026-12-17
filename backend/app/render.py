"""Deterministic local studio composites. No network, generated claims or inferred dimensions."""

import os
import re
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import get_args

from PIL import (
    Image,
    ImageChops,
    ImageColor,
    ImageDraw,
    ImageFilter,
    ImageFont,
    ImageOps,
)

from .schemas import REFERENCE, Create, Kind, Module, Settings

SIZES = {"normal": (970, 600), "premium": (1464, 600), "mobile": (600, 450)}
MODULES = get_args(Module)
ENGLISH = [
    "Overview",
    "Solutions",
    "Highlights",
    "Specifications",
    "Details",
    "Construction",
    "In use",
    "Our brand",
]
JAPANESE = ["商品紹介", "使い方", "特長", "仕様", "細部", "構造", "使用例", "ブランド"]
WHITE = (255, 255, 255)
INK = (24, 31, 36)


class LayoutError(ValueError):
    """The supplied text cannot be placed without losing information."""


@dataclass(frozen=True)
class Canvas:
    kind: str
    size: tuple[int, int]
    variant: int = 0
    module: str | None = None
    long: bool = False


def canvases(settings: Settings):
    x, y = map(int, settings.ratio.split(":"))
    scale = int(settings.quality[0]) * 1024 / max(x, y)
    for kind in get_args(Kind):
        for variant in range(settings.counts.get(kind, 0)):
            yield Canvas(kind, (round(x * scale), round(y * scale)), variant)
    ap = settings.aplus
    for size in ap.types:
        w, h = SIZES[size]
        if ap.mode == "new":
            for i, module in enumerate(ap.modules):
                yield Canvas("aplus_" + size, (w, h), i, module)
        else:
            long = ap.mode == "long"
            for i in range(ap.counts[size]):
                yield Canvas("aplus_" + size, (w, h * 3 if long else h), i, long=long)


def load_photo(path: Path, bound=2400) -> Image.Image:
    with Image.open(path) as image:
        image.draft("RGB", (bound, bound))
        image.thumbnail((bound, bound), Image.Resampling.LANCZOS)
        ImageOps.exif_transpose(image, in_place=True)
        return image.convert("RGBA")


def accent(image: Image.Image):
    sample = image.resize((56, 56))
    rgb = Image.new("RGB", sample.size, WHITE)
    rgb.paste(sample, mask=sample.getchannel("A"))
    palette = rgb.quantize(colors=6).convert("RGB")
    colors = sorted(palette.getcolors(), reverse=True)
    return next((color for _, color in colors if min(color) < 223), colors[0][1])


def subject(photo):
    """Only remove near-white pixels connected to an edge on white studio backdrops."""
    alpha = photo.getchannel("A")
    if alpha.getextrema()[0] == 255:
        small = photo.copy()
        small.thumbnail((500, 500))
        w, h = small.size
        corners = ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))
        if all(min(small.getpixel(p)[:3]) >= 235 for p in corners):
            r, g, b, _ = small.split()
            mask = ImageChops.darker(r, ImageChops.darker(g, b)).point(lambda v: 255 if v >= 234 else 0)
            for point in corners:
                ImageDraw.floodfill(mask, point, 128)
            mask = mask.point(lambda v: 0 if v == 128 else 255)
            # Near-white subjects without a reliable outline are safer left intact.
            if mask.histogram()[255] > w * h * 0.035:
                photo.putalpha(mask.resize(photo.size, Image.Resampling.LANCZOS))
    return photo.crop(photo.getbbox())


def mix(a, b, ratio):
    return tuple(round(x * (1 - ratio) + y * ratio) for x, y in zip(a, b))


def gradient(size, top, bottom):
    return ImageOps.colorize(Image.linear_gradient("L"), top, bottom).resize(size)


def box(size, left, top, right, bottom):
    w, h = size
    return round(w * left), round(h * top), round(w * right), round(h * bottom)


def place(canvas, product, bounds, *, detail=False):
    x, y, x1, y1 = bounds
    region = (x1 - x, y1 - y)
    if detail:
        image = ImageOps.fit(product, region, Image.Resampling.LANCZOS)
    else:
        scale = min(region[0] / product.width, region[1] / product.height)
        size = tuple(max(1, round(side * scale)) for side in product.size)
        image = product.resize(size, Image.Resampling.LANCZOS)
    point = (x + (region[0] - image.width) // 2, y + (region[1] - image.height) // 2)
    canvas.paste(image, point, image)


@lru_cache(maxsize=64)
def font(style, px):
    name = {
        "现代黑体": "simhei.ttf",
        "经典宋体": "simsun.ttc",
        "优雅衬线": "simkai.ttf",
        "简约无衬线": "Deng.ttf",
    }.get(style, "msyhbd.ttc")
    for path in (
        os.getenv("MEDIA_FONT"),
        name,
        "msyh.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "DejaVuSans.ttf",
    ):
        if path:
            try:
                return ImageFont.truetype(path, px)
            except OSError:
                continue
    return ImageFont.load_default(size=px)


def letter(canvas, text, bounds, style, color=INK, align="left", *, single_line=False):
    """Fit measured text to a bounded region, including unspaced CJK and multi-part sizes."""
    if not text:
        return
    draw = ImageDraw.Draw(canvas)
    x, y, right, bottom = bounds
    width, height = right - x, bottom - y
    px = min(height, round(min(canvas.size) * 0.085))
    while True:
        face = font(style, px)
        lines = [text] if single_line else []
        for row in [] if single_line else text.splitlines():
            line = ""
            # Keep Latin words together, but allow long codes to wrap by character.
            for word in re.findall(r"[a-zA-Z0-9-]+|.", row):
                if line and draw.textlength(line + word, font=face) > width:
                    lines.append(line.rstrip())
                    line = ""
                if draw.textlength(word, font=face) > width:
                    for char in word:
                        if line and draw.textlength(line + char, font=face) > width:
                            lines.append(line)
                            line = ""
                        line += char
                else:
                    line += word
            if line.strip():
                lines.append(line.strip())
        value = "\n".join(lines)
        space = max(1, px // 4)
        a, b, c, d = draw.multiline_textbbox((0, 0), value, font=face, align=align, spacing=space)
        if d - b <= height and c - a <= width:
            break
        if px <= 12 and len(text.splitlines()) > 1:
            # Reflow long vertical lists into horizontal rows on landscape canvases.
            text = "  ·  ".join(row.strip() for row in text.splitlines() if row.strip())
            px = min(height, round(min(canvas.size) * 0.085))
            continue
        if px <= 7:
            raise LayoutError("文字超出画布，请缩短尺寸或产品信息，或更换版式。")
        px = max(7, round(px * 0.87))
    ox = x + ((width - c + a) // 2 if align == "center" else 0)
    draw.multiline_text(
        (ox - a, y + (height - d + b) // 2 - b), value, font=face, fill=color, align=align, spacing=space
    )


def stage(product, size, color, variant):
    w, h = size
    paper, tint = mix(color, WHITE, 0.94), mix(color, WHITE, 0.64)
    canvas = gradient(size, paper, tint)
    draw = ImageDraw.Draw(canvas)
    r = round(min(w, h) * 0.46)
    x = round(w * (0.32 if variant % 2 == 0 else 0.68))
    y = round(h * (0.40 if variant < 2 else 0.31))
    draw.ellipse((x - r, y - r, x + r, y + r), fill=mix(paper, WHITE, 0.72))
    draw.rectangle(box(size, 0, 0.72, 1, 1), mix(tint, WHITE, 0.32))
    # A matte cylindrical plinth with a soft contact shadow.
    draw.rectangle(box(size, 0.075, 0.81, 0.925, 1), fill=mix(tint, WHITE, 0.65))
    draw.ellipse(box(size, 0.075, 0.73, 0.925, 0.89), fill=paper)
    mask = Image.new("L", (320, 320))
    ImageDraw.Draw(mask).ellipse((64, 251, 259, 265), fill=90)
    canvas.paste(mix(color, INK, 0.55), (0, 0, w, h), mask.filter(ImageFilter.GaussianBlur(6)).resize(size))
    margin = 0.10 + 0.022 * variant
    place(canvas, product, box(size, margin, margin, 1 - margin, 0.805))
    return canvas


def caption(config, target):
    language = config.brand.language
    index = MODULES.index(target.module) if target.module else 2
    if language == "英语":
        return ENGLISH[index].upper()
    if language == "日语":
        return JAPANESE[index]
    if "中文" in language:
        return MODULES[index]
    return f"{index + 1:02}"


def compose(config: Create, photos: list[Path], target: Canvas):
    size, variant, kind = target.size, target.variant, target.kind
    w, h = size
    if target.long:
        strip = Image.new("RGB", size, WHITE)
        for index, module in enumerate(("首屏海报", "产品细节", "核心优势")):
            part = replace(target, size=(w, h // 3), module=module, variant=variant + index, long=False)
            strip.paste(compose(config, photos, part), (0, index * h // 3))
        return strip
    brand = config.brand
    # Reference indices always address the original input order, including in long A+ sections.
    preferred = [photos[int(index) - 1] for index in REFERENCE.findall(config.description)]
    photos = list(dict.fromkeys(preferred + photos))
    photo = subject(load_photo(photos[variant % len(photos)]))
    color = accent(photo) if brand.color == "auto" else ImageColor.getrgb(brand.color)
    deep = mix(color, INK, 0.53)
    tint = mix(color, WHITE, 0.85)
    paper = mix(tint, WHITE, 0.55)
    gap = 0.075 + (variant % 4) * 0.023
    if kind == "white":
        canvas = Image.new("RGB", size, WHITE)
        place(canvas, photo, box(size, gap, gap, 1 - gap, 1 - gap))
        return canvas
    if kind == "scene":
        return stage(photo, size, color, variant)
    canvas = gradient(size, WHITE, paper)
    draw = ImageDraw.Draw(canvas)
    line = max(2, round(min(size) * 0.004))
    if kind == "size":
        place(canvas, photo, box(size, gap, 0.07, 0.91, 0.64 - gap * 0.25))
        draw.line(box(size, 0.12, 0.68, 0.9, 0.68), fill=deep, width=line)
        for x in [0.12, 0.9]:
            draw.line(box(size, x, 0.655, x, 0.705), fill=deep, width=line)
        letter(canvas, config.dimensions, box(size, 0.06, 0.73, 0.94, 0.95), brand.font, deep, "center")
        return canvas
    layout = config.settings.layouts.get(kind, "智能布局")
    if layout == "智能布局":
        layout = "左右分栏" if w >= h else "上下分栏"
    horizontal = layout == "左右分栏"
    if kind in ("detail", "comparison"):
        other = kind == "comparison" and len(photos) > 1
        secondary = subject(load_photo(photos[(variant + 1) % len(photos)])) if other else photo
        if kind == "detail":
            # Alternate crop centers and the position of the complete reference view.
            focus = [(0.5, 0.5), (0.33, 0.32), (0.67, 0.63), (0.5, 0.72)][variant]
            inset = [0.5, 0.24, 0.76, 0.39][variant]
            draw.rectangle(box(size, 0, 0.68, 1, 1), fill=tint)
            limits = box(photo.size, focus[0] - 0.26, focus[1] - 0.26, focus[0] + 0.26, focus[1] + 0.26)
            crop = photo.crop(limits) if limits[2] > limits[0] and limits[3] > limits[1] else photo
            place(canvas, crop, box(size, 0.045, 0.045, 0.955, 0.70), detail=True)
            draw.rounded_rectangle(
                box(size, inset - 0.16, 0.57, inset + 0.16, 0.95), radius=line * 6, fill=WHITE
            )
            place(canvas, photo, box(size, inset - 0.14, 0.60, inset + 0.14, 0.92))
        elif layout == "局部标注":
            middle = 0.31 + variant * 0.12
            place(canvas, photo, box(size, 0.08, 0.04, 0.92, 0.55))
            draw.rounded_rectangle(box(size, 0.12, 0.61, 0.88, 0.95), radius=line * 6, fill=tint)
            place(canvas, secondary, box(size, 0.15, 0.63, 0.85, 0.93), detail=not other)
            draw.line(box(size, middle, 0.36, 0.50, 0.61), fill=deep, width=line)
            cx, cy = round(w * middle), round(h * 0.36)
            draw.ellipse(
                (cx - 3 * line, cy - 3 * line, cx + 3 * line, cy + 3 * line),
                fill=WHITE,
                outline=deep,
                width=line,
            )
        else:
            units = (
                [(0.05, 0.08, 0.48, 0.92), (0.52, 0.08, 0.95, 0.92)]
                if horizontal
                else [(0.06, 0.05, 0.94, 0.48), (0.06, 0.52, 0.94, 0.95)]
            )
            for i, (x, y, x1, y1) in enumerate(units):
                draw.rounded_rectangle(box(size, x, y, x1, y1), radius=line * 6, fill=[WHITE, tint][i])
                inset = 0.018 + gap * 0.2
                place(
                    canvas,
                    secondary if i else photo,
                    box(size, x + inset, y + inset, x1 - inset, y1 - inset),
                    detail=bool(i and not other),
                )
        return canvas
    # Feature cards and A+ modules keep product facts verbatim.
    text = REFERENCE.sub("", config.description).strip()
    text = next((s.strip() for s in re.split(r"[\n。；]", text) if s.strip()), "")[:56]
    if target.module == "规格参数" and config.dimensions:
        text = config.dimensions
    if horizontal:
        panel, title, copy = (0.44, 0, 1, 1), (0.055, 0.26, 0.4, 0.39), (0.055, 0.42, 0.395, 0.76)
    else:
        panel, title, copy = (0, 0.4, 1, 1), (0.08, 0.055, 0.94, 0.15), (0.08, 0.17, 0.94, 0.35)
    x, y, x1, y1 = panel
    draw.rectangle(box(size, *panel), fill=tint)
    place(
        canvas,
        photo,
        box(size, x + gap * 0.5, y + gap * 0.5, x1 - gap * 0.5, y1 - gap * 0.5),
        detail=target.module in ("产品细节", "工艺结构"),
    )
    if layout == "局部标注":
        draw.line(box(size, 0.32, 0.43, 0.58, 0.60), fill=deep, width=line)
        cx, cy = round(w * 0.58), round(h * 0.60)
        draw.ellipse(
            (cx - 3 * line, cy - 3 * line, cx + 3 * line, cy + 3 * line), fill=WHITE, outline=deep, width=line
        )
    letter(canvas, caption(config, target), box(size, *title), brand.font, deep, single_line=True)
    letter(canvas, text, box(size, *copy), brand.font)
    return canvas
