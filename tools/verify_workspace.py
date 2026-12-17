"""Read-only smoke checks against the standalone loopback server."""

import argparse
import json
import re
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "frontend/src/catalog.json"
PREFIX = "/api/media/v1"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify(port):
    catalog = json.loads(CATALOG.read_text(encoding="utf8"))
    paths = {item["path"] for item in catalog}
    check(len(paths) == len(catalog), "菜单地址存在重复")
    base = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=base, trust_env=False, timeout=15) as client:
        index = client.get("/").raise_for_status()
        check("磊励创作" in index.text, "入口标识不符")
        for path in sorted(paths):
            page = client.get(path).raise_for_status()
            check(page.content == index.content, f"入口返回内容不符 {path}")
        for path in ("/unknown-tool", "/assets/missing.css", PREFIX + "/missing"):
            check(client.get(path).status_code == 404, f"不应回退到首页 {path}")
        files = {"/mark.svg", "/fashion.png", "/collection.png", "/showcase.png"}
        files.update(re.findall(r'(?:href|src)="(/assets/[^"]+)"', index.text))
        check(len(files) >= 6, "未找到完整的前端入口资源")
        for path in sorted(files):
            data = client.get(path).raise_for_status()
            check(
                data.content and "text/html" not in data.headers["content-type"], path
            )
        schema = client.get("/openapi.json").raise_for_status().json()["paths"]
        for path in (
            "/creations",
            "/imports",
            "/plans",
            "/batches",
            "/dispatch",
            "/dispatch/estimate",
            "/providers",
            "/assets",
            "/visual",
            "/visual/save-assets",
            "/visual/export/archive",
            "/films",
            "/films/upload",
            "/intel/ocr",
            "/intel/run",
            "/intel/batch",
            "/ops/products",
            "/ops/similar",
            "/ops/tickets",
        ):
            check(PREFIX + path in schema, f"缺少接口 {path}")
        caps = client.get(PREFIX + "/capabilities").raise_for_status().json()
        check(
            caps["video"] and caps["batch_execution"] and len(caps["profiles"]) == 6,
            "版位缺失",
        )
        for path in ("/films/capabilities", "/ops/regions", "/dispatch"):
            client.get(PREFIX + path).raise_for_status()
        print(
            f"已检查 {len(paths)} 个页面地址、{len(files)} 个静态资源、3 个错误地址。"
        )
        print(f"OpenAPI 共 {len(schema)} 个路径，版位 {len(caps['profiles'])} 个。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5178)
    verify(parser.parse_args().port)
