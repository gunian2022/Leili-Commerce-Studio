"""Plan each canvas and render a local composition or one provider response."""

import re

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageOps

from .render import (
    INK,
    WHITE,
    accent,
    box,
    gradient,
    letter,
    load_photo,
    mix,
    place,
    stage,
    subject,
)
from .visual_cloud import generate
from .visual_config import (
    Clothing,
    Cutout,
    Eraser,
    Poster,
    Retouch,
    Swap,
    Target,
    Translation,
    VisualConfig,
)
from .visual_pixels import cutout, erase, original, retouch, white_backdrop


def dimensions(config, target, sample):
    if target.kind in ("single", "long"):
        return 970, 1800 if target.kind == "long" else 600
    if config.ratio != "auto":
        w, h = map(int, config.ratio.split(":"))
    elif sample:
        with Image.open(sample) as image:
            w, h = image.size
            if image.getexif().get(274) in (5, 6, 7, 8):
                w, h = h, w
    else:
        w, h = 1, 1
    scale = 1024 * int(config.quality[0]) / max(w, h)
    return max(1, round(w * scale)), max(1, round(h * scale))


def palette(config, product):
    if config.brand.color != "auto":
        return ImageColor.getrgb(config.brand.color)
    return accent(product) if product else (68, 83, 166)


def headline(text, limit):
    return re.sub(r"\s+", " ", text.strip())[:limit]


def poster(config, target, photos, size):
    n = target.variant
    product = subject(load_photo(photos[n % len(photos)])) if photos else None
    color = palette(config, product)
    deep, paper = mix(color, INK, 0.62), mix(color, WHITE, 0.92)
    dark = n in (1, 3)
    fg, bg = (WHITE, deep) if dark else (deep, paper)
    canvas = gradient(size, bg, mix(bg, color, 0.22))
    draw = ImageDraw.Draw(canvas)
    style = config.brand.font
    wide = size[0] > size[1] * 1.16
    flip = n >= 2
    if product:
        if wide:
            photo_bounds = (
                (0.035, 0.07, 0.49, 0.93) if flip else (0.51, 0.07, 0.965, 0.93)
            )
            left, right, top, bottom = (
                (0.54, 0.94, 0.12, 0.88) if flip else (0.06, 0.46, 0.12, 0.88)
            )
        else:
            photo_bounds = (
                (0.12, 0.04, 0.88, 0.53) if flip else (0.12, 0.47, 0.88, 0.96)
            )
            left, right, top, bottom = (
                (0.08, 0.92, 0.54, 0.95) if flip else (0.08, 0.92, 0.05, 0.46)
            )
        draw.ellipse(
            box(size, *photo_bounds), fill=mix(bg, WHITE, 0.26 if dark else 0.62)
        )
        place(canvas, product, box(size, *photo_bounds))
    else:
        left, right, top, bottom = 0.085, 0.915, 0.2, 0.8
        if flip:
            draw.polygon(
                [
                    (0.4 * size[0], size[1]),
                    (size[0], size[1]),
                    (size[0], 0.25 * size[1]),
                ],
                fill=mix(bg, color, 0.35),
            )
        else:
            draw.ellipse(box(size, 0.53, -0.22, 1.24, 0.48), fill=mix(bg, color, 0.32))

    def block(a, b):
        return box(
            size, left, top + (bottom - top) * a, right, top + (bottom - top) * b
        )

    terms = isinstance(config, Poster)
    promotion = config.options.promotion.strip() if terms else ""
    heading = config.prompt.strip() or promotion
    body = config.description.strip()
    if not heading:
        heading, body = body, ""
    offer = ""
    if terms:
        offer = "  ·  ".join(
            part
            for part in [
                promotion if promotion != heading else "",
                f"{config.options.currency} {config.options.price}".strip(),
                config.options.deadline,
            ]
            if part
        )
    draw.rectangle(block(0, 0.016), fill=fg)
    letter(
        canvas,
        headline(heading, 88),
        block(0.06, 0.46 if body or offer else 0.95),
        style,
        fg,
    )
    letter(canvas, headline(body, 124), block(0.5, 0.72 if offer else 0.99), style, fg)
    if offer:
        draw.rounded_rectangle(block(0.77, 1), radius=max(3, min(size) // 80), fill=fg)
        letter(canvas, offer, block(0.79, 0.98), style, bg, "center")
    return canvas


def clothing(config, target, photos, refs, size):
    kind, n = target.kind, target.variant
    if kind == "long":
        canvas = Image.new("RGB", size, WHITE)
        for i, part in enumerate(("model", "social", "feature")):
            section = clothing(config, Target(part, "", i), photos, refs, (970, 600))
            canvas.paste(section, (0, i * 600))
        return canvas
    product = subject(load_photo(photos[n % len(photos)]))
    other = (
        subject(load_photo(photos[(n + 1) % len(photos)]))
        if len(photos) > 1
        else product
    )
    color = palette(config, product)
    deep, tint = mix(color, INK, 0.6), mix(color, WHITE, 0.8)
    if kind == "scene":
        return stage(product, size, color, n)
    canvas = gradient(size, WHITE, tint)
    draw = ImageDraw.Draw(canvas)
    font = config.brand.font
    line = max(2, min(size) // 200)
    margin = n * 0.025
    if kind == "model":
        # Keep the reference frame intact. Local rendering cannot simulate a try-on.
        if refs:
            hero = load_photo(refs[0])
            if size[0] >= size[1]:
                place(canvas, hero, box(size, 0, 0, 0.54, 1), detail=True)
                place(
                    canvas, product, box(size, 0.57, 0.08 + margin, 0.97, 0.92 - margin)
                )
            else:
                place(canvas, hero, box(size, 0, 0, 1, 0.76), detail=True)
                draw.rounded_rectangle(
                    box(size, 0.55, 0.56, 0.96, 0.97),
                    radius=min(size) // 32,
                    fill=WHITE,
                )
                place(canvas, product, box(size, 0.58, 0.58, 0.93, 0.95))
                letter(
                    canvas,
                    headline(config.description.split("，")[0], 24),
                    box(size, 0.045, 0.80, 0.51, 0.96),
                    font,
                    deep,
                )
        else:
            place(canvas, product, box(size, 0.08, 0.05 + margin, 0.92, 0.81 - margin))
            draw.line(box(size, 0.4, 0.84, 0.6, 0.84), fill=deep, width=line)
            letter(
                canvas,
                headline(config.description or config.prompt, 44),
                box(size, 0.065, 0.86, 0.935, 0.98),
                font,
                deep,
                "center",
            )
    elif kind == "size":
        place(canvas, product, box(size, 0.1, 0.04 + margin, 0.9, 0.61 - margin))
        draw.line(box(size, 0.11, 0.66, 0.89, 0.66), fill=deep, width=line)
        for x in [0.11, 0.89]:
            draw.line(box(size, x, 0.64, x, 0.68), fill=deep, width=line)
        letter(
            canvas,
            config.options.dimensions,
            box(size, 0.065, 0.715, 0.935, 0.95),
            font,
            deep,
            "center",
        )
    elif kind == "social":
        place(canvas, product, box(size, 0.035, 0.045, 0.62, 0.955))
        draw.rectangle(box(size, 0.6, 0, 1, 1), fill=WHITE)
        place(canvas, other, box(size, 0.63, 0.05, 0.97, 0.47), detail=True)
        place(canvas, product, box(size, 0.63, 0.53 + margin, 0.97, 0.95 - margin))
    else:
        hero = kind == "single"
        draw.rectangle(box(size, 0.47, 0, 1, 1), fill=deep if hero else tint)
        place(canvas, product, box(size, 0.5, 0.06 + margin, 0.97, 0.94 - margin))
        facts = re.split(r"[。；\n]", config.description.strip(), maxsplit=1)
        title = facts[0] or config.prompt
        body = facts[1] if len(facts) > 1 else ""
        letter(
            canvas, headline(title, 45), box(size, 0.045, 0.13, 0.435, 0.44), font, deep
        )
        letter(
            canvas, headline(body, 106), box(size, 0.045, 0.48, 0.435, 0.88), font, INK
        )
    return canvas


def swap(config, target, photos, reference, size):
    # Local strength controls the contribution and defocus of the reference.
    # No promise of semantic subject removal on a local composite.
    contribution, blur = {
        "weak": (0.16, 0.04),
        "medium": (0.42, 0.021),
        "strong": (0.72, 0.008),
        "exact": (1, 0),
    }[config.options.strength]
    sample = load_photo(reference, 2048)
    scene = ImageOps.fit(sample.convert("RGB"), size, Image.Resampling.LANCZOS)
    if blur:
        scene = scene.filter(ImageFilter.GaussianBlur(max(1, round(min(size) * blur))))
    canvas = Image.blend(
        Image.new("RGB", size, mix(accent(sample), WHITE, 0.78)), scene, contribution
    )
    n = target.variant
    photo = load_photo(photos[n % len(photos)])
    product = subject(white_backdrop(photo) if config.options.white_key else photo)
    bounds = [
        (0.1, 0.09, 0.9, 0.91),
        (0.04, 0.14, 0.8, 0.92),
        (0.2, 0.13, 0.96, 0.91),
        (0.16, 0.055, 0.84, 0.82),
    ]
    left, top, right, bottom = bounds[n]
    if len(photos) > 1:
        for i in range(1, len(photos)):
            detail = subject(load_photo(photos[(n + i) % len(photos)], 768))
            x = 0.5 + (i - len(photos) * 0.5) * 0.23
            draw = ImageDraw.Draw(canvas)
            draw.rounded_rectangle(
                box(size, x - 0.1, 0.77, x + 0.1, 0.965),
                radius=round(min(size) * 0.02),
                fill=WHITE,
            )
            place(canvas, detail, box(size, x - 0.086, 0.785, x + 0.086, 0.95))
        bottom -= 0.17
    place(canvas, product, box(size, left, top, right, bottom))
    return canvas


def render(config: VisualConfig, target: Target, photos, refs, cloud, key):
    if isinstance(config, Cutout):
        return cutout(original(photos[target.index]), config.options)
    if isinstance(config, Retouch):
        return retouch(original(photos[0]), config.options)
    if isinstance(config, Eraser):
        return erase(original(photos[0]), config.options)
    if isinstance(config, Translation):
        photos = [photos[target.index]]
    if isinstance(config, Swap):
        refs = [refs[target.index]]
    sample = refs[0] if isinstance(config, Swap) else next(iter(photos), None)
    size = dimensions(config, target, sample)
    if config.model == "cloud":
        return generate(cloud, config, target, photos + refs, size, key)
    if isinstance(config, Clothing):
        return clothing(config, target, photos, refs, size)
    if isinstance(config, Swap):
        return swap(config, target, photos, refs[0], size)
    return poster(config, target, photos, size)
