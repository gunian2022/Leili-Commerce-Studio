"""Expand a cross-platform production plan offline. No uploads or model calls."""
import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KINDS = ("white", "scene", "feature", "comparison", "size", "detail")
FIELDS = ("sku", "name", "assets", "targets", "dimensions", "facts")
COLUMNS = ("id", "sku", "target", "profile", "platform", "kind", "ordinal",
           "width", "height", "duration_sec", "path")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
TARGET = re.compile(r"[A-Z]{2}/[a-z]{2,3}(?:-[A-Za-z]{2,8}){0,2}")
RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", re.IGNORECASE)


def parse_images(spec):
    result = {}
    for part in spec.split(","):
        key, _, val = part.strip().partition("=")
        if key not in KINDS or val not in ("1", "2", "3", "4") or key in result:
            raise ValueError(f"图种或数量错误（1–4，不能重复） {part}")
        result[key] = int(val)
    return result


def price_arg(text):
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("单价须为有效数字") from exc


def load_items(path=None, demo=None):
    if demo is not None:
        if not 1 <= demo <= 5000:
            raise ValueError("演示数量应为 1–5000")
        return [{"sku": f"DEMO-{i:04}", "name": f"样品{i}", "assets": f"front-{i}",
                 "targets": "US/en-US|JP/ja-JP", "dimensions": "7 cm × 20 cm",
                 "facts": "示例容量 450 mL，与 300 mL 款对比"}
                for i in range(1, demo + 1)]
    if path.stat().st_size > 10_000_000:
        raise ValueError("CSV 文件超过 10 MB")
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f, strict=True)
        if not rows.fieldnames or sorted(rows.fieldnames) != sorted(FIELDS):
            raise ValueError(f"表头须包含且仅包含 {','.join(FIELDS)}")
        result = []
        for row in rows:
            if None in row or None in row.values():
                raise ValueError(f"第 {rows.line_num} 行列数不匹配")
            if any(v.strip() for v in row.values()):
                result.append({**{k: v.strip() for k, v in row.items()}, "_row": rows.line_num})
                if len(result) > 5000:
                    raise ValueError("离线示例最多 5000 行")
    if not result:
        raise ValueError("没有有效的商品行")
    return result


def get_profiles(selection=None):
    rows = json.loads((ROOT / "examples/profiles.json").read_text(encoding="utf-8"))
    available = {p["id"]: p for p in rows}
    keys = list(available) if selection is None else selection.split(",")
    if len(available) != len(rows) or len(set(keys)) != len(keys) or set(keys) - set(available):
        raise ValueError("未知或重复的版位 ID")
    for key in keys:
        p = available[key]
        for name in ("platform", "version", "id", "extension"):
            if not IDENTIFIER.fullmatch(p[name]) or RESERVED.fullmatch(p[name]):
                raise ValueError(f"版位字段不安全 {key}")
        if p["kind"] not in ("image", "video") or min(p["width"], p["height"]) <= 0:
            raise ValueError(f"版位参数错误 {key}")
    return [available[key] for key in keys]


def validate(items, images, need_images):
    seen = set()
    errors = []
    for n, item in enumerate(items, 2):
        sku = item["sku"]
        issues = []
        if not IDENTIFIER.fullmatch(sku) or RESERVED.fullmatch(sku) or sku.lower() in seen:
            issues.append("SKU 无效、保留或重复")
        seen.add(sku.lower())
        if not item["name"]:
            issues.append("缺商品名")
        assets = item["assets"].split("|")
        if not 1 <= len(assets) <= 9 or len(set(assets)) != len(assets) or any(not a.strip() for a in assets):
            issues.append("需要 1–9 个不重复的素材 ID")
        targets = item["targets"].split("|")
        if (len({t.lower() for t in targets}) != len(targets)
                or any(not TARGET.fullmatch(t) for t in targets)):
            issues.append("市场/语言格式有误或重复")
        if need_images and "size" in images and not item["dimensions"]:
            issues.append("尺寸图缺 dimensions")
        if need_images and "comparison" in images and not item["facts"]:
            issues.append("对比图缺 facts")
        if issues:
            errors.append(f"第 {item.get('_row', n)} 行 " + "，".join(issues))
    if errors:
        raise ValueError("\n".join(errors[:30]) + f"\n错误行数 {len(errors)}")


def expand(items, profiles, images, videos):
    """Yield one main deliverable per row. IDs are planning keys, never billing keys."""
    for item in items:
        for target in item["targets"].split("|"):
            for p in profiles:
                quantities = images if p["kind"] == "image" else {"video": videos}
                for kind, count in quantities.items():
                    for i in range(1, count + 1):
                        path = (f"{item['sku']}/{target}/{p['platform']}/{p['id']}/"
                                f"{p['version']}/{kind}-{i:02}.{p['extension']}")
                        yield {"id": hashlib.sha256(path.encode()).hexdigest()[:24],
                               "sku": item["sku"], "target": target, "profile": p["id"],
                               "platform": p["platform"], "kind": kind, "ordinal": i,
                               "width": p["width"], "height": p["height"],
                               "duration_sec": p.get("duration_sec", 0), "path": path}


def plan(items, profiles, images, videos=1, clip_seconds=5, prices=None):
    pics = [p for p in profiles if p["kind"] == "image"]
    films = [p for p in profiles if p["kind"] == "video"]
    if videos < 1 or clip_seconds < 0 or any(clip_seconds > p["duration_sec"] for p in films):
        raise ValueError("创意数量须为正数，单条生成秒数不能超出成片时长")
    validate(items, images, bool(pics))
    targets = sum(len(i["targets"].split("|")) for i in items)
    timeline_count = len(items) * videos if films else 0
    result = {
        "sku_count": len(items), "sku_targets": targets,
        "master_images": len(items) * sum(images.values()) if pics else 0,
        "timelines": timeline_count, "voice_tracks": targets * videos if films else 0,
        "generated_backgrounds": len(items) * images.get("scene", 0) if pics else 0,
        "generated_seconds": timeline_count * clip_seconds,
        "images": targets * sum(images.values()) * len(pics),
        "videos": targets * videos * len(films),
        "by_profile": {p["id"]: targets * (videos if p["kind"] == "video"
                                           else sum(images.values())) for p in profiles},
    }
    result["total_files"] = result["images"] + result["videos"]
    result["partial_cost_cny"] = None
    if prices is not None:
        units = ("generated_backgrounds", "generated_seconds", "voice_tracks")
        cost = sum(Decimal(result[name]) * price for name, price in zip(units, prices, strict=True))
        result["partial_cost_cny"] = format(cost, ".2f")
    return result


def write_manifest(path, rows, summary):
    counts = Counter()
    with path.open("x", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
            counts[row["profile"]] += 1
    if counts != summary["by_profile"]:
        raise RuntimeError("计划与清单不一致")


def main():
    parser = argparse.ArgumentParser(description="跨平台主文件预检（只规划，不发起生成）")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", type=int)
    source.add_argument("--input", type=Path)
    parser.add_argument("--profiles", help="逗号分隔版位 ID，默认全部")
    parser.add_argument("--images", default=",".join(f"{k}=1" for k in KINDS))
    parser.add_argument("--videos", type=int, default=1)
    parser.add_argument("--clip-seconds", type=int, default=5)
    for arg in ("image", "second", "voice"):
        parser.add_argument(f"--{arg}-price", type=price_arg)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    try:
        prices = (args.image_price, args.second_price, args.voice_price)
        if any(p is not None for p in prices):
            if any(p is None or not p.is_finite() or p < 0 for p in prices):
                raise ValueError("需同时指定三项非负单价")
        else:
            prices = None
        items = load_items(args.input, args.demo)
        profiles = get_profiles(args.profiles)
        images = parse_images(args.images)
        summary = plan(items, profiles, images, args.videos, args.clip_seconds, prices)
        if args.manifest:
            write_manifest(args.manifest, expand(items, profiles, images, args.videos), summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    except (ValueError, OSError, csv.Error, InvalidOperation) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
