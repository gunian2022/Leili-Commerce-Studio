import re
from datetime import datetime
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

Kind = Literal["white", "scene", "feature", "comparison", "size", "detail"]
Layout = Literal["智能布局", "左右分栏", "上下分栏", "局部标注"]
Size = Literal["normal", "premium", "mobile"]
Module = Literal[
    "首屏海报",
    "解决方案",
    "核心优势",
    "规格参数",
    "产品细节",
    "工艺结构",
    "使用场景",
    "品牌理念",
]
Ratio = Literal["1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"]
Count = Annotated[int, Field(ge=1, le=4)]
Label = Annotated[str, Field(min_length=1, max_length=80, pattern=r"\S")]
FileID = Annotated[str, Field(pattern="^[0-9a-f]{32}$")]
AssetIDs = Annotated[list[FileID], Field(min_length=1, max_length=9)]
MAX_OUTPUTS = 48
REFERENCE = re.compile(r"@图(\d+)")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=False)


class Brand(Body):
    color: str = Field(pattern="^(auto|#[0-9a-fA-F]{6})$")
    font: Literal["智能字体", "现代黑体", "经典宋体", "优雅衬线", "简约无衬线"]
    platform: Label
    country: Label
    language: Label
    notes: str = Field(max_length=500)


class APlus(Body):
    mode: Literal["new", "old", "long"]
    types: list[Size] = Field(max_length=3)
    modules: list[Module] = Field(max_length=8)
    counts: dict[Size, Count]

    @model_validator(mode="after")
    def compatible(self):
        if len(set(self.types)) != len(self.types) or len(set(self.modules)) != len(
            self.modules
        ):
            raise ValueError("A+ 类型和模块不能重复")
        if self.mode == "new":
            if "mobile" in self.types and "premium" not in self.types:
                raise ValueError("手机 A+ 需要同时选择高级 A+")
            if self.types and not self.modules:
                raise ValueError("请至少选择一个 A+ 内容模块")
        else:
            allowed = {"normal"} if self.mode == "old" else {"normal", "premium"}
            if set(self.types) - allowed or self.modules:
                raise ValueError("A+ 类型或模块不适用于当前版式")
            if set(self.types) - self.counts.keys():
                raise ValueError("请填写所选 A+ 的生成数量")
        return self

    def total(self) -> int:
        if self.mode == "new":
            return len(self.types) * len(self.modules)
        return sum(self.counts[size] for size in self.types)


class Settings(Body):
    counts: dict[Kind, Count]
    quality: Literal["1K", "2K", "4K"]
    ratio: Ratio
    layouts: dict[Literal["feature", "comparison"], Layout]
    aplus: APlus

    def total(self) -> int:
        return sum(self.counts.values()) + self.aplus.total()

    @model_validator(mode="after")
    def output_limit(self):
        if not 1 <= self.total() <= MAX_OUTPUTS:
            raise ValueError(f"每次请选择 1–{MAX_OUTPUTS} 张图片")
        return self


def normalize_references(value: str, count: int) -> str:
    if "@已移除" in value:
        raise ValueError("请先处理已移除的图片引用")

    def normalize_reference(match: re.Match[str]) -> str:
        ref = match.group(1)
        if not re.fullmatch(r"[1-9１-９]", ref) or int(ref) > count:
            raise ValueError("产品信息里有失效的图片引用")
        return f"@图{int(ref)}"

    return REFERENCE.sub(normalize_reference, value)


class References(Body):
    asset_ids: AssetIDs
    description: str = Field(max_length=2600)

    @model_validator(mode="after")
    def references(self):
        if len(set(self.asset_ids)) != len(self.asset_ids):
            raise ValueError("请移除重复素材")
        self.description = normalize_references(self.description, len(self.asset_ids))
        return self


class Assist(References):
    use_cloud: bool = False
    provider_id: FileID | None = None


class Create(References):
    model: Literal["local", "cloud"]
    provider_id: FileID | None = Field(None, exclude_if=lambda value: value is None)
    brand: Brand
    settings: Settings
    dimensions: str = Field(max_length=200)

    @model_validator(mode="after")
    def product_facts(self):
        if self.model == "local" and self.provider_id:
            raise ValueError("本地排版不能指定云端模型")
        if "size" in self.settings.counts and not self.dimensions.strip():
            raise ValueError("生成尺寸图前请填写商品尺寸")
        if "comparison" in self.settings.counts and not self.description.strip():
            raise ValueError("请在产品信息中填写对比依据，或取消对比图")
        return self


class Download(Body):
    ids: list[FileID] = Field(min_length=1, max_length=100)


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int


class FileView(BaseModel):
    id: str
    url: str
    width: int
    height: int


class AssetView(FileView):
    name: str
    created_at: datetime


class OutputView(FileView):
    kind: str
    module: Module | None


class JobView(BaseModel):
    id: str
    status: Literal["queued", "running", "succeeded", "failed"]
    created_at: datetime
    config: Create
    outputs: list[OutputView]
    error: str | None
    total: int


class PresetView(BaseModel):
    id: str
    name: str
    config: Brand | Settings
    official: bool
    favorite: bool


def binary_response(*formats: str):
    return {
        200: {
            "content": {
                fmt: {"schema": {"type": "string", "format": "binary"}}
                for fmt in formats
            }
        }
    }
