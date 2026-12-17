"""Single-shot Gemini Interactions requests. Never follow provider-supplied URLs."""

import base64
import tempfile
from pathlib import Path

from fastapi import HTTPException

from .cloud import clean_image
from .dispatch import invoke
from .film_encode import ffmpeg, input_file, inspect_clip
from .providers import resolve_provider

BASE = "https://generativelanguage.googleapis.com/v1beta"
MODEL = "gemini-omni-1.2-flash"
UNCERTAIN = (
    "云端视频请求中断或未返回可验证的成片，请先核对服务商记录及用量。系统不会自动重发。"
)


def resolve(db, store, owner, provider_id):
    provider = resolve_provider(db, store, owner, provider_id)
    if (
        provider.kind != "gemini"
        or provider.url != BASE
        or provider.image_model != MODEL
    ):
        raise HTTPException(
            422, "云端视频只支持 Google 官方 v1beta 的 Gemini Omni 1.2 Flash 配置"
        )
    return provider


def normalize_clip(path):
    # Re-encode only the first visual and audio streams, stripping private tags, filenames and attachments.
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        output = Path(tmp) / "input.mp4"
        ffmpeg(
            [
                *input_file(path),
                "-map",
                "0:V:0",
                "-map",
                "0:a:0?",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-t",
                "15",
                "-vf",
                "scale=1280:1280:force_original_aspect_ratio=decrease:force_divisible_by=2,fps=24",
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-preset",
                "veryfast",
                "-b:v",
                "3000k",
                "-maxrate",
                "3600k",
                "-bufsize",
                "3000k",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                str(output),
            ]
        )
        return output.read_bytes()


def payload(store, recipe):
    parts = []
    size = 0

    def attach(kind, mime, raw):
        nonlocal size
        size += len(raw)
        if size > 13 * 1024**2:
            raise ValueError("参考素材过大")
        parts.append(
            {
                "type": kind,
                "mime_type": mime,
                "data": base64.b64encode(raw).decode("ascii"),
            }
        )

    mode = recipe["remote_mode"]
    if recipe["clips"]:
        attach("video", "video/mp4", normalize_clip(store.existing(recipe["clips"][0])))
    for file_id in recipe["images"]:
        attach("image", "image/jpeg", clean_image(store.existing(file_id), 1024))

    prompt = "\n".join(
        filter(None, [recipe["name"], recipe["facts"], recipe["script"]])
    )
    seconds = recipe["duration"]
    output = {"type": "video", "resolution": str(recipe["quality"]) + "p"}
    if mode == "create":
        output.update(duration=f"{seconds}s", aspect_ratio=recipe["ratio"])
    elif mode == "edit":
        prompt = (
            "Edit the uploaded video. Preserve the duration and framing.\n" + prompt
        )
    else:
        # For extension the prompt specifies the additional time, not a total clip duration.
        prompt = (
            f"Extend this video by {seconds} seconds at the end. Keep the original clip. Do not add speech.\n"
            + prompt
        )
    parts.append({"type": "text", "text": prompt})
    return {
        "model": MODEL,
        "store": False,
        "background": False,
        "stream": False,
        "input": parts,
        "response_format": output,
    }


def generate(store, job, path):
    with store.session() as db:
        provider = resolve(db, store, job.owner, job.config["provider_id"])
    body = payload(store, job.config)
    return invoke(
        store,
        job,
        "video",
        job.config["provider_id"],
        job.id,
        provider,
        lambda client: request_video(client, body, path),
    )


def request_video(provider, body, path):
    provider.image_timeout = 600
    result = provider._post("/interactions", json=body)
    if result.get("status") != "completed" or result.get("model") != MODEL:
        raise ValueError("未完成")
    videos = [
        part
        for step in result["steps"]
        if step.get("type") == "model_output"
        for part in step["content"]
        if part.get("type") == "video"
    ]
    if (
        len(videos) != 1
        or videos[0].get("mime_type") != "video/mp4"
        or "uri" in videos[0]
    ):
        raise ValueError("不支持外部链接")
    raw = base64.b64decode(videos[0]["data"], validate=True)
    if not (512 <= len(raw) <= 24 * 1024**2) or raw[4:8] != b"ftyp":
        raise ValueError("无效 MP4")
    path.write_bytes(raw)
    meta = inspect_clip(path, ".mp4")
    if not (
        0 < meta["seconds"] <= 31
        and 16 <= min(meta["width"], meta["height"])
        and max(meta["width"], meta["height"]) <= 4096
    ):
        raise ValueError("无效视频尺寸或时长")
    ffmpeg(
        [
            "-xerror",
            *input_file(path),
            "-map",
            "0:V:0",
            "-map",
            "0:a:0?",
            "-t",
            "31",
            "-f",
            "null",
            "-",
        ],
        timeout=60,
    )
    return {
        "status": "succeeded",
        "seconds": meta["seconds"],
        "width": meta["width"],
        "height": meta["height"],
    }
