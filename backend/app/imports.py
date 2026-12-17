"""Bounded, non-executing SKU table reader. Asset names are references, never paths."""

import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

from fastapi import APIRouter, Form, HTTPException, UploadFile
from fastapi.responses import Response
from openpyxl import load_workbook
from pydantic import ValidationError
from sqlalchemy import select

from .auth import Owner
from .plans import Product, Target
from .storage import Asset, Database

router = APIRouter()
COLUMNS = {
    "sku": "sku",
    "商品编码": "sku",
    "name": "name",
    "商品名称": "name",
    "assets": "assets",
    "图片": "assets",
    "targets": "targets",
    "目标市场": "targets",
    "dimensions": "dimensions",
    "商品尺寸": "dimensions",
    "facts": "facts",
    "卖点": "facts",
}
MAX_ROWS = 5000


@router.get("/imports/template")
def template(owner: Owner):
    return Response(
        (
            "sku,name,assets,targets,dimensions,facts\r\n"
            "CUP-001,随行杯,cup.jpg,US/en-US,7 x 18 cm,450 mL\r\n"
            "BAG-002,手提包,bag.jpg|bag-side.jpg,US/en-US|JP/ja-JP,22 x 15 cm,双层收纳\r\n"
        ).encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=sku-template.csv"},
    )


def rows(raw, ext):
    if ext == ".csv":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeError:
            text = raw.decode("gb18030")
        yield from csv.reader(io.StringIO(text, newline=""), strict=True)
    elif ext == ".xlsx":
        with ZipFile(io.BytesIO(raw)) as archive:
            if (
                len(archive.infolist()) > 300
                or sum(f.file_size for f in archive.infolist()) > 20 * 1024**2
            ):
                raise HTTPException(413, "Excel 解压后超过限制，请分表导入")
            if any(f.filename.endswith("vbaProject.bin") for f in archive.infolist()):
                raise HTTPException(422, "请移除宏后再导入")
        book = load_workbook(
            io.BytesIO(raw), read_only=True, data_only=False, keep_links=False
        )
        try:
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            for cells in sheet.iter_rows():
                if any(c.data_type == "f" for c in cells):
                    raise HTTPException(422, "请将公式粘贴为值再上传")
                yield [str(c.value) if c.value is not None else "" for c in cells]
        finally:
            book.close()
    else:
        raise HTTPException(422, "请选择 CSV 或 XLSX 表格")


def parse(raw, ext):
    data = []
    for index, row in enumerate(rows(raw, ext), 1):
        if index > MAX_ROWS + 1:
            raise HTTPException(413, "单次最多 5000 行商品，请拆分表格")
        if len(row) > 32 or any(len(s) > 3000 for s in row):
            raise HTTPException(422, f"第 {index} 行列数或字段长度超限")
        if not any(s.strip() for s in row):
            continue
        if not data:
            labels = [COLUMNS.get(s.strip().lower(), s.strip().lower()) for s in row]
            if not {"sku", "assets"} <= set(labels) or len(set(labels)) != len(labels):
                raise HTTPException(422, "表头需包含 sku 和 assets，列名不能重复")
            data.append(None)
        else:
            if len(row) > len(labels) and any(row[len(labels) :]):
                raise HTTPException(
                    422, f"第 {index} 行超出表头列数，含逗号的字段需要引号包裹"
                )
            data.append(
                (index, dict(zip(labels, [s.strip() for s in row], strict=False)))
            )
    if len(data) < 2:
        raise HTTPException(422, "没有可用的商品行")
    return data[1:]


def lookup(db, owner, keys, bindings):
    found = {}
    matches = {}
    for names, column in (
        (sorted(keys), Asset.name),
        (sorted(keys | set(bindings.values())), Asset.id),
    ):
        for index in range(0, len(names), 400):
            stmt = select(Asset.name, Asset.id).where(
                Asset.owner == owner,
                Asset.deleted.is_(False),
                column.in_(names[index : index + 400]),
            )
            for name, aid in db.execute(stmt):
                found[aid] = aid
                matches.setdefault(name, set()).add(aid)
    for name, ids in matches.items():
        if len(ids) == 1:
            found.setdefault(name, next(iter(ids)))
    for name, aid in bindings.items():
        if aid not in found or found[aid] != aid:
            raise HTTPException(422, "所选图片不在当前资源池中，请重新上传")
        found[name] = aid
    return found


@router.post("/imports")
def import_table(
    file: UploadFile, db: Database, owner: Owner, bindings: str = Form("{}")
):
    raw = file.file.read(5 * 1024**2 + 1)
    if len(raw) > 5 * 1024**2:
        raise HTTPException(413, "表格不能超过 5 MiB")
    try:
        mapping = json.loads(bindings)
        if not isinstance(mapping, dict) or any(
            not isinstance(v, str) or len(v) != 32 or len(k) > 240
            for k, v in mapping.items()
        ):
            raise ValueError
        data = parse(raw, Path(file.filename or "").suffix.lower())
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - malformed OOXML may raise parser-specific errors
        raise HTTPException(
            422, "无法解析表格或素材对应关系，请使用模板检查格式"
        ) from None
    keys = {s.strip() for _, r in data for s in r.get("assets", "").split("|")}
    if len(keys) > 45000:
        raise HTTPException(422, "图片数量超限，请检查列分隔符")
    resolved = lookup(db, owner, keys, mapping)
    seen = set()
    items = []
    errors = []
    for index, r in data:
        sku = r.get("sku", "")
        try:
            if not sku or len(sku) > 80 or sku.casefold() in seen:
                raise ValueError("SKU 为空、超过 80 字或重复")
            seen.add(sku.casefold())
            names = [v.strip() for v in r.get("assets", "").split("|")]
            if not 1 <= len(names) <= 9:
                raise ValueError("每个 SKU 需要 1–9 张图")
            missing = next((n for n in names if n not in resolved), None)
            if missing is not None:
                raise ValueError(
                    "图片缺失或重名，请重新选择同名文件或填资源 ID " + missing[:120]
                )
            ids = [resolved[n] for n in names]
            if len(ids) != len(set(ids)):
                raise ValueError("同一商品重复引用图片")
            targets = []
            for pair in (r.get("targets") or "US/en-US").split("|"):
                market, _, locale = pair.strip().partition("/")
                targets.append(Target(market=market.upper(), locale=locale))
            if len({(t.market, t.locale.lower()) for t in targets}) != len(targets):
                raise ValueError("目标市场和语言重复")
            item = Product(
                product_version=sku,
                name=r.get("name", "") or sku,
                ordered_assets=ids,
                targets=targets,
                dimensions=r.get("dimensions", ""),
                facts=r.get("facts", ""),
            )
            items.append(item.model_dump())
        except ValidationError:
            errors.append(
                {
                    "row": index,
                    "sku": sku[:80],
                    "reason": "检查字段长度和市场格式，例如 US/en-US|JP/ja-JP",
                }
            )
        except ValueError as err:
            errors.append({"row": index, "sku": sku[:80], "reason": str(err)})
    return {"rows": len(data), "items": items, "errors": errors}
