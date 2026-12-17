"""FFmpeg is invoked only with server-generated filenames and closed input formats."""

import hashlib
import itertools
import json
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .movie import score
from .render import WHITE, letter, load_photo, place

FPS = 25
FORMATS = {
    ".mp4": ("mov", "video/mp4"),
    ".mov": ("mov", "video/quicktime"),
    ".mp3": ("mp3", "audio/mpeg"),
    ".wav": ("wav", "audio/wav"),
}


def ffmpeg(args, *, timeout=120, info=False, cwd=None):
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "info" if info else "error",
        "-filter_threads",
        "2",
        "-filter_complex_threads",
        "2",
        "-max_alloc",
        "268435456",
        *args,
    ]
    try:
        proc = subprocess.run(
            cmd,
            stderr=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            timeout=timeout,
            cwd=cwd,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("媒体解码或合成失败") from exc
    return proc.stderr.decode("utf-8", errors="replace")


def input_file(path, fmt="mov"):
    # Force the demuxer even when a playlist or URL is disguised as a movie.
    return ["-protocol_whitelist", "file", "-threads", "2", "-f", fmt, "-i", str(path)]


def inspect_clip(path, ext):
    fmt, mime = FORMATS[ext]
    video = fmt == "mov"
    check = (
        ["-map", "0:V:0", "-frames:v", "1"]
        if video
        else ["-map", "0:a:0", "-frames:a", "1"]
    )
    log = ffmpeg(
        [*input_file(path, fmt), *check, "-f", "null", "-"], info=True, timeout=15
    )
    match = re.search(r"(?m)^  Duration: (\d+):(\d+):([\d.]+)", log)
    if not match:
        raise ValueError
    h, m, s = match.groups()
    length = round(int(h) * 3600 + int(m) * 60 + float(s), 3)
    width = height = 0
    if video:
        # Output dimensions include phone rotation metadata after autorotation.
        out = log.partition("Output #0,")[2]
        dimensions = re.search(r"(?m)^  Stream .*Video: .*? (\d+)x(\d+)[, \[]", out)
        if not dimensions or not re.search(r"frame=\s*[1-9]", log):
            raise ValueError
        width, height = map(int, dimensions.groups())
    audio = bool(re.search(r"(?m)^  Stream #0:\d+.*?: Audio: ", log))
    if not audio and not video:
        raise ValueError
    return {
        "width": width,
        "height": height,
        "seconds": length,
        "mime": mime,
        "audio": audio,
        "fmt": fmt,
    }


def detect_cuts(path, source_length, duration):
    log = ffmpeg(
        [
            *input_file(path),
            "-map",
            "0:V:0",
            "-vf",
            "fps=10,scale=160:90,select='gt(scene,0.24)',showinfo",
            "-t",
            "60",
            "-an",
            "-f",
            "null",
            "-",
        ],
        info=True,
        timeout=90,
    )
    cuts = []
    for raw in re.findall(r"(?m)^\[Parsed_showinfo_\d+ .*?pts_time:([0-9.]+)", log):
        point = round(float(raw) * duration / source_length, 3)
        if (cuts[-1] if cuts else 0) + 0.48 <= point <= duration - 0.48:
            cuts.append(point)
            if len(cuts) == 23:
                break
    return cuts


def title_layer(path, size, text):
    image = Image.new("RGBA", size)
    w, h = size
    x = int(w * 0.085)
    y = int(h * 0.76)
    band = round(min(w, h) * 0.155)
    ImageDraw.Draw(image).rounded_rectangle(
        (x, y, w - x, y + band), radius=round(band * 0.15), fill=(13, 14, 17, 215)
    )
    letter(
        image,
        text,
        (x + 18, y + 8, w - x - 18, y + band - 8),
        "智能字体",
        WHITE,
        align="center",
    )
    image.save(path, compress_level=1)


def photo_layer(path, size, source):
    photo = load_photo(source)
    w, h = size
    base = Image.new("RGB", photo.size, WHITE)
    base.paste(photo, mask=photo.getchannel("A"))
    sample = ImageOps.fit(base, (max(2, w // 8), max(2, h // 8))).filter(
        ImageFilter.GaussianBlur(10)
    )
    background = Image.blend(
        sample, Image.new("RGB", sample.size, (24, 24, 27)), 0.32
    ).resize(size)
    place(background, photo, (0, 0, w, h))
    background.save(path, compress_level=1)


def video_codec():
    return [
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
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
    ]


def delivery(dest, seconds):
    return [
        "-t",
        str(seconds),
        "-map_metadata",
        "-1",
        "-c:a",
        "aac",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(dest),
    ]


def captions(r):
    if not r["captions"]:
        return []
    if r["shots"]:
        return r["shots"]
    text = r["script"]
    if not text and r["tool"] in {"video-creation", "product-video-pro"}:
        text = "\n".join(filter(None, [r["name"], r["facts"]]))
    return [part[:72] for part in re.split(r"[。！？\n]+", text) if part.strip()][:24]


def slideshow(store, job, root, dest):
    r = job.config
    w, h = job.width, job.height
    length = job.seconds
    photos = r["images"]
    titles = captions(r)
    cuts = []
    if r["tool"] == "video-replica":
        ref = job.sources[0]
        cuts = detect_cuts(store.existing(ref["id"]), ref["seconds"], length)
    if not cuts:
        count = max(len(photos), len(titles), len(r["shots"]))
        cuts = [round(length * i / count, 3) for i in range(1, count)]
    marks = [0, *[round(pos * FPS) for pos in cuts], round(length * FPS)]
    # Encoding one shot at a time keeps memory bounded for large photo sets.
    parts = []
    for i, (start, end) in enumerate(itertools.pairwise(marks)):
        name = f"part{i}.mp4"
        parts.append(f"file {name}\n")
        source_id = photos[i % len(photos)]
        n = end - start
        zoom = "0.034" if r["model"] == "studio" else "0.065"
        direction = "+" if i % 2 else "-"
        graph = (
            f"[0:v]scale=iw*2:ih*2,zoompan=z='1+{zoom}*(1{direction}cos(PI*on/{n}))':"
            f"x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':s={w}x{h}:d={n}:fps={FPS},setsar=1"
        )
        args = ["-i", "photo.png"]
        text = titles[i % len(titles)] if titles else ""
        cache = None
        if job.tool == "product-video-pro":
            # Reuse unchanged silent shots without sharing customer material between owners.
            data = json.dumps([1, job.owner, source_id, graph, text]).encode()
            cache = (
                store.root / "film_shots" / (hashlib.sha256(data).hexdigest() + ".mp4")
            )
            cache.parent.mkdir(exist_ok=True)
            if cache.is_file() and not cache.is_symlink():
                shutil.copyfile(cache, root / name)
                continue
        photo_layer(root / "photo.png", (w, h), store.existing(source_id))
        if text:
            title_layer(root / "title.png", (w, h), text)
            args += ["-i", "title.png"]
            graph += "[bg];[bg][1:v]overlay=repeatlast=1"
        ffmpeg(
            [
                *args,
                "-filter_complex",
                graph + "[v]",
                "-map",
                "[v]",
                "-frames:v",
                str(n),
                *video_codec(),
                name,
            ],
            cwd=root,
        )
        if cache is not None:
            staged = root / "cache.mp4"
            shutil.copyfile(root / name, staged)
            staged.replace(cache)
    (root / "shots.txt").write_text("".join(parts), encoding="ascii")
    args = [
        "-f",
        "concat",
        "-safe",
        "1",
        "-i",
        "shots.txt",
    ]
    output = ["-map", "0:v:0", "-c:v", "copy"]
    if r["audio"] and r["sounds"]:
        streams = []
        tags = ""
        for i, source in enumerate(job.sources, 1):
            args.extend(input_file(store.existing(source["id"]), source["fmt"]))
            streams.append(
                f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}]"
            )
            tags += f"[a{i}]"
        graph = ";".join(streams) + f";{tags}concat=n={len(streams)}:v=0:a=1,apad[mix]"
        output += ["-filter_complex", graph, "-map", "[mix]"]
    elif r["audio"]:
        with wave.open(str(root / "track.wav"), "wb") as wavefile:
            wavefile.setnchannels(1)
            wavefile.setsampwidth(2)
            wavefile.setframerate(48000)
            wavefile.writeframes(score(0))
        args += ["-stream_loop", "-1", "-i", "track.wav"]
        output += ["-map", "1:a"]
    ffmpeg([*args, *output, *delivery(dest, length)], cwd=root)
    return cuts


def timeline(store, job, root, dest):
    r = job.config
    edit = r["tool"] == "video-editing"
    w, h = job.width, job.height
    speed = r["speed"] if edit else 1
    start = r["start"] if edit else 0
    args = []
    graph = []
    tags = ""
    for i, clip in enumerate(job.sources):
        length = job.seconds if edit else clip["seconds"]
        if start:
            args.extend(["-ss", str(start)])
        args.extend(input_file(store.existing(clip["id"])))
        fit = f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos"
        video = (
            f"[{i}:V:0]setpts=(PTS-STARTPTS)/{speed},fps={FPS},trim=duration={length},"
        )
        if r["effect"] == "blur":
            video += (
                f"split[fg][bg];[bg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=22:2[b];"
                f"[fg]{fit}[f];[b][f]overlay=(W-w)/2:(H-h)/2"
            )
        else:
            video += fit + f",pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
        effect = {
            "warm": ",colorbalance=rm=.12:bm=-.10",
            "cool": ",colorbalance=bm=.13:rm=-.09",
            "mono": ",hue=s=0",
            "sharp": ",unsharp=5:5:0.85",
        }.get(r["effect"], "")
        graph.append(video + effect + f",format=yuv420p,setsar=1,settb=AVTB[v{i}]")
        tags += f"[v{i}]"
        if r["audio"]:
            if clip["audio"]:
                audio = f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,atempo={speed},apad"
            else:
                audio = "anullsrc=r=48000:cl=stereo"
            graph.append(audio + f",atrim=duration={length},asetpts=PTS-STARTPTS[a{i}]")
            tags += f"[a{i}]"
    n = len(job.sources)
    graph.append(
        tags
        + f"concat=n={n}:v=1:a={int(r['audio'])}[base]"
        + ("[a]" if r["audio"] else "")
    )
    last = "base"
    if r["effect"] == "product":
        layer = Image.new("RGBA", (w, h))
        bounds = (round(w * 0.29), round(h * 0.22), round(w * 0.71), round(h * 0.68))
        ImageDraw.Draw(layer).rounded_rectangle(bounds, radius=24, fill="white")
        place(layer, load_photo(store.existing(r["images"][0])), bounds)
        layer.save(root / "product.png")
        args.extend(["-i", "product.png"])
        graph.append(f"[base][{n}:v]overlay=repeatlast=1[product]")
        last = "product"
        n += 1
    texts = captions(r)
    for i, text in enumerate(texts):
        title = f"text{i}.png"
        title_layer(root / title, (w, h), text)
        args.extend(["-i", title])
        step = job.seconds / len(texts)
        graph.append(
            f"[{last}][{n + i}:v]overlay=repeatlast=1:enable='between(t,{step * i},{step * (i + 1)})'[t{i}]"
        )
        last = f"t{i}"
    args += ["-filter_complex", ";".join(graph), "-map", f"[{last}]"]
    if r["audio"]:
        args += ["-map", "[a]"]
    ffmpeg([*args, *video_codec(), *delivery(dest, job.seconds)], cwd=root, timeout=720)
    return []


def encode(store, job, dest):
    with tempfile.TemporaryDirectory(dir=store.root) as tmp:
        render = timeline if job.tool in {"video-editing", "video-merge"} else slideshow
        cuts = render(store, job, Path(tmp), dest)
        if dest.stat().st_size < 512:
            raise ValueError("输出不完整")
        return cuts
