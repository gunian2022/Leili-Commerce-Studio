"""Reports use only the supplied terms and the owner's chosen reference images."""

import re
import unicodedata
from functools import lru_cache

from fastapi import HTTPException
from PIL import Image, ImageChops, ImageOps, ImageStat

from .assets import ordered_paths
from .intel_text import mark_terms
from .storage import Asset, owned

SCOPE = "仅比对所选参考资料，未检索在线权利数据库。相似度与命中均需人工复核，不能判断侵权或可用性。"


def canonical(s):
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def term_index(s):
    # English names require token boundaries, Chinese phrases can be embedded in sentences.
    compiled = []
    for value in mark_terms(s):
        key = canonical(value)
        left = r"(?<![a-z0-9])" if re.match("[a-z0-9]", key) else ""
        right = r"(?![a-z0-9])" if re.match("[a-z0-9]", key[-1]) else ""
        compiled.append((value, key, re.compile(left + re.escape(key) + right)))
    return compiled


def check_terms(text, index):
    normalized = canonical(text)
    return [
        name
        for name, key, pattern in index
        if key in normalized and pattern.search(normalized)
    ]


def words_report(text, index):
    hits = check_terms(text, index)
    return {
        "hits": hits,
        "text": (
            f"命中 {len(hits)} 个参考词\n"
            + "、".join(hits)
            + "\n请逐项核对原文、品牌来源和授权记录。"
            if hits
            else "本次未命中参考词，请继续核对拼写变体、图形标识和授权记录。"
        ),
        "notes": f"US · 参考词 {len(index)} 个 · {SCOPE}",
    }


def thumbnail(path):
    try:
        with Image.open(path) as img:
            img.draft("RGB", (256, 256))
            resized = ImageOps.contain(ImageOps.exif_transpose(img), (32, 32)).convert(
                "RGBA"
            )
            bg = Image.new("RGB", (32, 32), "white")
            bg.paste(
                resized,
                ((32 - resized.width) // 2, (32 - resized.height) // 2),
                resized.getchannel("A"),
            )
            return bg
    except (OSError, ValueError):
        raise HTTPException(422, "无法读取图片，请重新上传") from None


def similarity(a, b):
    # Compare layout at two scales. The score measures pixel differences, not legal risk.
    diff = ImageChops.difference(a, b)
    rgb = sum(ImageStat.Stat(diff).mean) / 3
    gray = ImageChops.difference(
        a.convert("L").resize((12, 12)), b.convert("L").resize((12, 12))
    )
    lum = ImageStat.Stat(gray).mean[0]
    return round(100 * (1 - (rgb * 0.7 + lum * 0.3) / 255), 1)


def compare_images(db, store, owner, p):
    @lru_cache(maxsize=24)
    def load(key):
        record = owned(db, Asset, owner, key)
        if record.deleted:
            raise HTTPException(404, "素材已移出资源池")
        return record, thumbnail(ordered_paths(db, store, owner, [key])[0])

    refs = [load(key) for key in dict.fromkeys(p.refs)]
    index = term_index(p.terms) if p.terms.strip() else []

    def compare(key, transcript=""):
        asset, img = load(key)
        matches = sorted(
            [
                {"id": item.id, "name": item.name, "score": similarity(img, ref)}
                for item, ref in refs
                if item.id != key
            ],
            key=lambda x: -x["score"],
        )
        tips = [f"{asset.name}　{asset.width} × {asset.height} px"]
        if matches:
            tips.append(
                "最相似参考图　"
                + matches[0]["name"]
                + f"（{matches[0]['score']} / 100）"
            )
        else:
            tips.append("未选择其他参考图，仅完成图像质量检查。")
        if min(asset.width, asset.height) < 512:
            tips.append("短边不足 512 px，建议补充清晰原图。")
        if ImageStat.Stat(img.convert("L")).stddev[0] < 12:
            tips.append("画面亮度变化小，建议补充对比度更高的细节图。")
        if p.tool == "patent":
            tips.append(
                "US · 逐一对照整体轮廓、各部件比例与连接方式，补充正面、背面和侧视图。"
            )
        elif p.tool == "copyright":
            tips.append("检查图案主体、线条与构图。留存原稿、来源、作者及授权范围。")
        else:
            tips.append("请核对包装上的文字与图形标志。")
        hits = []
        if p.tool in {"image-mark", "batch-risk"}:
            body = (p.body if p.tool == "image-mark" else transcript).strip()
            if body:
                tips.append("核对文字\n" + body)
            if body and index:
                report = words_report(body, index)
                tips.append(report["text"])
                hits = report["hits"]
            elif body:
                tips.append("未提供参考词，未做文字比对。")
            else:
                tips.append("未提供图中文字，未做文字比对。")
        return {
            "text": "\n\n".join(tips),
            "matches": matches,
            "hits": hits,
            "notes": SCOPE,
        }

    return compare
