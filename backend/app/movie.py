"""Three product shots, original instrumental bed, vertical delivery-safe type."""

import math
import subprocess
import tempfile
import wave
from array import array
from functools import lru_cache
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageColor, ImageDraw, ImageOps

from .render import INK, WHITE, accent, letter, load_photo, mix
from .schemas import REFERENCE


@lru_cache(maxsize=4)
def score(variant):
    """An original 96 bpm arpeggio. Attack and release ramps prevent clicks."""
    rate = 48000
    output = array("h")
    sequence = (
        0,
        7,
        12,
        16,
        14,
        7,
        0,
        4,
        5,
        12,
        17,
        12,
        9,
        7,
        2,
        7,
        0,
        7,
        12,
        16,
        14,
        12,
        7,
        4,
    )
    notes = {}
    for i, note in enumerate(sequence):
        pair = (note, (0, 5, 0)[i // 8])
        if pair not in notes:
            step = math.tau * 196 * 2 ** ((note + variant * 2) / 12) / rate
            bass = math.tau * 98 * 2 ** ((pair[1] + variant * 2) / 12) / rate
            sound = array("h")
            for j in range(30000):
                e = min(1, j / 550, (30000 - j) / 2200) * math.exp(-j / 10200)
                y = (
                    math.sin(j * step)
                    + 0.16 * math.sin(2 * j * step)
                    + 0.46 * math.sin(bass * j)
                )
                sound.append(int(y * e * 4950))
            notes[pair] = sound
        output.extend(notes[pair])
    return output.tobytes()


def poster(config, photos, profile, index, variant):
    w, h = profile["width"], profile["height"]
    source = load_photo(photos[(index + variant) % len(photos)])
    color = (
        accent(source)
        if config.brand.color == "auto"
        else ImageColor.getrgb(config.brand.color)
    )
    dark = mix(color, INK, 0.74)
    bg = dark if index == 1 else mix(color, WHITE, 0.91)
    fg = WHITE if index == 1 else dark
    card = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(card)
    # Keep key text inside a common central zone away from the platform controls.
    margin = {"tiktok": 0.105, "instagram": 0.09, "facebook": 0.085}[
        profile["platform"]
    ]
    x = round(w * margin)
    y = int(h * 0.155)
    target = (int(w * 0.79), int(h * 0.5))
    base = Image.new("RGB", source.size, WHITE)
    base.paste(source, mask=source.getchannel("A"))
    if index == 1:
        frame = ImageOps.fit(
            base,
            target,
            Image.Resampling.LANCZOS,
            centering=(0.5, 0.36 + variant * 0.055),
        )
    else:
        pad = 40 if index == 2 else 10
        frame = Image.new("RGB", target, WHITE)
        visual = ImageOps.contain(
            base, (target[0] - pad * 2, target[1] - pad * 2), Image.Resampling.LANCZOS
        )
        frame.paste(
            visual, ((target[0] - visual.width) // 2, (target[1] - visual.height) // 2)
        )
    mask = Image.new("L", frame.size)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, frame.width - 1, frame.height - 1), radius=42, fill=255
    )
    # The text and mask stay still. Only the product inside the cutout moves.
    card.putalpha(255)
    card.paste((0, 0, 0, 0), (x, y + 60, x + target[0], y + 60 + target[1]), mask)
    for i in range(3):
        stride = target[0] // 3
        left = x + i * stride
        d.rounded_rectangle(
            (left, y, left + stride - 10, y + 8),
            radius=4,
            fill=fg if i == index else mix(bg, fg, 0.24),
        )
    return card, frame, fg, x, y + target[1] + 100, y + 60


def movie(dest: Path, config, photos, profile, variant, name, facts, music):
    fps = profile["fps"]
    seconds = profile["duration_sec"]
    if fps != 30 or seconds != 15 or profile["sample_rate"] != 48000:
        raise ValueError("未支持的视频配方")
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-filter_complex_threads",
        "2",
    ]
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp)
        graph = ""
        style = {"tiktok": 0, "instagram": 1, "facebook": 2}[profile["platform"]]
        for i in range(3):
            image, frame, fg, x, y, top = poster(config, photos, profile, i, variant)
            copy = REFERENCE.sub("", facts).strip()
            headline = name
            if i == 1 and copy:
                headline = copy.splitlines()[0][:70]
            if i == 2 and config.dimensions:
                headline = config.dimensions
            letter(
                image,
                headline,
                (x, y, image.width - x - 25, y + 184),
                config.brand.font,
                fg,
            )
            if i == 0 and copy:
                letter(
                    image,
                    copy.splitlines()[0][:56],
                    (x, y + 188, image.width - x - 25, y + 257),
                    config.brand.font,
                    fg,
                )
            for part, layer in enumerate((frame, image)):
                file = root / f"shot-{i}-{part}.png"
                layer.save(file, compress_level=2)
                command += ["-framerate", str(fps), "-i", str(file)]
            reverse = (variant + style + i) % 2
            motion = "1+cos(PI*on/164)" if reverse else "1-cos(PI*on/164)"
            amount = (0.034, 0.068, 0.026)[i]
            graph += (
                f"[{2 * i}:v]scale=iw*3:ih*3:flags=bicubic,format=yuv444p,"
                f"zoompan=z='1+{amount}*({motion})':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
                f"d=165:s={frame.width}x{frame.height}:fps={fps},setsar=1,"
                f"pad={image.width}:{image.height}:{x}:{top}[pic{i}];"
                f"[pic{i}][{2 * i + 1}:v]overlay=format=yuv444:repeatlast=1,format=yuv444p,setsar=1[v{i}];"
            )
        track = root / "music.wav"
        with wave.open(str(track), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(48000)
            wav.writeframes(score(variant) if music else bytes(48000 * seconds * 2))
        trans = ["slideleft", "fade", "smoothup", "slideright"][(variant + style) % 4]
        graph += f"[v0][v1]xfade=transition={trans}:duration=0.5:offset=5[m];[m][v2]xfade=transition=fade:duration=0.5:offset=10,format=yuv420p[out]"
        command += [
            "-i",
            str(track),
            "-filter_complex",
            graph,
            "-map",
            "[out]",
            "-map",
            "6:a",
            "-t",
            str(seconds),
            "-c:v",
            "libx264",
            "-threads",
            "3",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-maxrate",
            "10M",
            "-bufsize",
            "12M",
            "-r",
            str(fps),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(dest),
        ]
        subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=True,
            timeout=180,
        )
        if not 1024 < dest.stat().st_size <= 300_000_000:
            raise ValueError("视频成品大小异常")
