"""Local single-image adjustments, brush repair, and foreground isolation."""

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageOps

from .render import LayoutError, box, place
from .visual_config import CutoutOptions, EraserOptions, RetouchOptions


def original(path):
    with Image.open(path) as image:
        ImageOps.exif_transpose(image, in_place=True)
        return image.convert("RGBA")


def retouch(source, options: RetouchOptions):
    image = source.convert("RGB")
    for effect, amount in (
        (ImageEnhance.Brightness, options.brightness),
        (ImageEnhance.Contrast, options.contrast),
        (ImageEnhance.Color, options.saturation),
        (ImageEnhance.Sharpness, options.sharpness),
    ):
        if amount:
            image = effect(image).enhance(1 + amount / 100)
    image.putalpha(source.getchannel("A"))
    return image


def erase(source, options: EraserOptions):
    # Bound Telea's working set on large uploads. Paste only masked pixels into
    # the full-resolution source so the rest remains bit-for-bit unchanged.
    preview = source.copy()
    preview.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    w, h = preview.size
    mask = Image.new("L", preview.size)
    brush = ImageDraw.Draw(mask)
    for stroke in options.strokes:
        r = max(1, round(stroke.radius * min(w, h)))
        points = [(round(x * (w - 1)), round(y * (h - 1))) for x, y in stroke.points]
        brush.line(points, fill=255, width=2 * r + 1, joint="curve")
        for x, y in [points[0], points[-1]]:
            brush.ellipse((x - r, y - r, x + r, y + r), fill=255)
    if mask.getextrema()[0]:
        raise LayoutError("请在笔迹周围保留未涂抹的图像区域")
    marked = np.asarray(mask)
    repaired = Image.fromarray(
        cv2.inpaint(np.asarray(preview.convert("RGB")), marked, 4, cv2.INPAINT_TELEA)
    )
    alpha = preview.getchannel("A")
    if alpha.getextrema()[0] < 255:
        alpha = Image.fromarray(
            cv2.inpaint(np.asarray(alpha), marked, 4, cv2.INPAINT_TELEA)
        )
    repaired.putalpha(alpha)
    if preview.size != source.size:
        repaired = repaired.resize(source.size, Image.Resampling.LANCZOS)
        mask = mask.resize(source.size, Image.Resampling.NEAREST)
    source.paste(repaired, (0, 0), mask)
    return source


def foreground(source):
    if source.getchannel("A").getextrema()[0] < 255:
        return source
    preview = source.convert("RGB")
    preview.thumbnail((900, 900), Image.Resampling.LANCZOS)
    w, h = preview.size
    if min(w, h) < 6:
        raise LayoutError("抠图需要可分辨的主体和背景，请换一张较大的图片")
    pixels = np.asarray(preview)
    edges = np.concatenate([pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]])
    # On solid studio backdrops, remove only the region connected to the edges.
    # Enclosed white print and other interior highlights remain intact.
    bg = np.median(edges, axis=0).astype(np.int16)
    dist = np.abs(pixels.astype(np.int16) - bg).max(axis=2)
    if (np.abs(edges - bg).max(axis=1) < 24).mean() >= 0.83:
        _, labels = cv2.connectedComponents(
            (dist < 29).astype(np.uint8), connectivity=4
        )
        border = np.unique(
            np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])
        )
        mask = ~np.isin(labels, border[border > 0])
    else:
        # Estimate foreground from a thin border when the background is textured.
        mask = np.zeros((h, w), dtype=np.uint8)
        gap = max(1, round(0.025 * min(w, h)))
        cv2.grabCut(
            pixels,
            mask,
            (gap, gap, w - 2 * gap, h - 2 * gap),
            None,
            None,
            4,
            cv2.GC_INIT_WITH_RECT,
        )
        mask = (mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)
    if not mask.any() or mask.all():
        raise LayoutError("未能分离主体，请使用边界清楚、主体完整的商品图")
    alpha = cv2.GaussianBlur(mask.astype(np.uint8) * 255, (3, 3), 0.65)
    source.putalpha(
        Image.fromarray(alpha).resize(source.size, Image.Resampling.LANCZOS)
    )
    return source


def white_backdrop(source):
    """Remove white even through closed handles. Intended for saturated products only."""
    if source.getchannel("A").getextrema()[0] < 255:
        return source
    # Process bounded strips. Unmix against white before compositing to avoid
    # white fringes and let neutral drop shadows tint the new background.
    for top in range(0, source.height, 128):
        rect = (0, top, source.width, min(top + 128, source.height))
        rgb = np.asarray(source.crop(rect), dtype=np.float32)[:, :, :3]
        dark = 255 - rgb.min(axis=2)
        chroma = dark + rgb.max(axis=2) - 255
        alpha = np.maximum.reduce((dark, 2.25 * chroma, 5 * dark - 320)).clip(0, 255)
        alpha[dark < 10] = 0
        unmix = (255 - (255 - rgb) * 255 / np.maximum(alpha[:, :, None], 1)).clip(
            0, 255
        )
        rgba = np.dstack([unmix, alpha]).round().astype(np.uint8)
        source.paste(Image.fromarray(rgba), (0, top))
    if not source.getbbox():
        raise LayoutError("没有可分辨的主体，请关闭白底镂空处理")
    return source


def cutout(source, options: CutoutOptions):
    image = white_backdrop(source) if options.white_key else foreground(source)
    if options.size == "original":
        if options.background == "transparent":
            return image
        canvas = Image.new("RGBA", image.size, options.background)
        canvas.alpha_composite(image)
        return canvas
    side = int(options.size)
    bg = options.background if options.background != "transparent" else (0, 0, 0, 0)
    canvas = Image.new("RGBA", (side, side), bg)
    product = image.crop(image.getbbox())
    # Preserve alpha without multiplying semi-transparent edge pixels twice.
    if options.background == "transparent":
        fitted = ImageOps.contain(
            product, (round(side * 0.9), round(side * 0.9)), Image.Resampling.LANCZOS
        )
        canvas.paste(fitted, ((side - fitted.width) // 2, (side - fitted.height) // 2))
    else:
        canvas = canvas.convert("RGB")
        place(canvas, product, box(canvas.size, 0.05, 0.05, 0.95, 0.95))
    return canvas
