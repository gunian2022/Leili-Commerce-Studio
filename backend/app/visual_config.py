"""Validated per-tool inputs and stable, resumable image ordering."""

from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, model_validator

from .schemas import Body, Brand, Count, FileID, Label, Ratio, normalize_references

Adjustment = Annotated[int, Field(ge=-100, le=100)]
Coordinate = Annotated[float, Field(ge=0, le=1)]
Point = Annotated[list[Coordinate], Field(min_length=2, max_length=2)]
ClothingKind = Literal["model", "scene", "social", "feature", "size"]
CLOTHING = {
    "model": "模特图",
    "scene": "场景图",
    "social": "种草图",
    "feature": "卖点图",
    "size": "尺码图",
}
STRENGTH = {
    "weak": "弱参考",
    "medium": "中等参考",
    "strong": "强参考",
    "exact": "完全参考",
}


class ClothingOptions(Body):
    counts: dict[ClothingKind, Count] = Field(min_length=1)
    dimensions: str = Field("", max_length=500)
    style: str = Field("", max_length=200)
    template: str = Field("", max_length=200)
    aplus: Literal["none", "single", "long"] = "none"

    @model_validator(mode="after")
    def size_table(self):
        if "size" in self.counts and not self.dimensions.strip():
            raise ValueError("生成尺码图前请填写尺码信息")
        return self


class SwapOptions(Body):
    white_key: bool = Field(False, exclude_if=lambda v: not v)
    strength: Literal["weak", "medium", "strong", "exact"] = "medium"


class PosterOptions(Body):
    promotion: str = Field("", max_length=200)
    price: str = Field("", pattern=r"^(?:\d{1,12}(?:\.\d{1,4})?)?$")
    currency: str = Field("", max_length=12)
    deadline: str = Field("", max_length=10)

    @model_validator(mode="after")
    def terms(self):
        if bool(self.price) != bool(self.currency.strip()):
            raise ValueError("活动价格和币种请同时填写")
        if self.deadline:
            try:
                date.fromisoformat(self.deadline)
            except ValueError:
                raise ValueError("活动截止日期无效") from None
        return self


class RetouchOptions(Body):
    brightness: Adjustment = 5
    contrast: Adjustment = 10
    saturation: Adjustment = 5
    sharpness: Adjustment = 25


class Stroke(Body):
    points: list[Point] = Field(min_length=1, max_length=10000)
    radius: float = Field(ge=0.001, le=0.5)


class EraserOptions(Body):
    strokes: list[Stroke] = Field(min_length=1, max_length=250)

    @model_validator(mode="after")
    def limit_points(self):
        if sum(len(s.points) for s in self.strokes) > 20000:
            raise ValueError("笔迹太多，请分次消除")
        return self


class TranslationOptions(Body):
    source: Label = "自动识别"
    targets: list[Label] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def unique_languages(self):
        self.targets = [s.strip() for s in self.targets]
        if len({s.casefold() for s in self.targets}) != len(self.targets):
            raise ValueError("目标语言不能重复")
        return self


class CutoutOptions(Body):
    white_key: bool = Field(False, exclude_if=lambda v: not v)
    background: str = Field(
        "transparent", pattern="^(transparent|white|#[a-fA-F0-9]{6})$"
    )
    size: Literal["original", "1601", "2000", "4096"] = "original"


class VisualBase(Body):
    assets: list[FileID] = Field(min_length=1, max_length=1)
    references: list[FileID] = Field(default_factory=list, max_length=0)
    prompt: str = Field("", max_length=2600)
    description: str = Field("", max_length=2600)
    brand: Brand
    model: Literal["local", "cloud"] = "local"
    provider_id: FileID | None = None
    ratio: Literal["auto"] | Ratio = "auto"
    quality: Literal["1K", "2K", "4K"] = "1K"
    count: Count = 1

    @model_validator(mode="after")
    def check_inputs(self):
        if self.model == "local" and self.provider_id:
            raise ValueError("本地工具不能指定云端模型")
        for ids in [self.assets, self.references]:
            if len(ids) != len(set(ids)):
                raise ValueError("同一组素材不能重复")
        if self.tool in (
            "goods-image",
            "clothing-image-set",
            "product-scene-swap",
            "marketing-poster",
        ):
            self.description = normalize_references(self.description, len(self.assets))
            self.prompt = normalize_references(self.prompt, len(self.assets))
        return self


class Goods(VisualBase):
    tool: Literal["goods-image"]
    assets: list[FileID] = Field(default_factory=list, max_length=9)
    prompt: str = Field("", max_length=5000)
    description: str = Field("", max_length=5000)
    options: Body = Field(default_factory=Body)

    @model_validator(mode="after")
    def needs_input(self):
        if not self.assets and not self.prompt.strip():
            raise ValueError("请填写创作提示词或选择图片")
        return self


class Clothing(VisualBase):
    tool: Literal["clothing-image-set"]
    assets: list[FileID] = Field(min_length=1, max_length=9)
    references: list[FileID] = Field(default_factory=list, max_length=1)
    options: ClothingOptions


class Swap(VisualBase):
    tool: Literal["product-scene-swap"]
    assets: list[FileID] = Field(min_length=1, max_length=4)
    references: list[FileID] = Field(min_length=1, max_length=8)
    options: SwapOptions = Field(default_factory=SwapOptions)


class Poster(VisualBase):
    tool: Literal["marketing-poster"]
    assets: list[FileID] = Field(min_length=1, max_length=9)
    prompt: str = Field("", max_length=5000)
    description: str = Field("", max_length=5000)
    options: PosterOptions = Field(default_factory=PosterOptions)


class Retouch(VisualBase):
    tool: Literal["product-retouching"]
    model: Literal["local"] = "local"
    options: RetouchOptions = Field(default_factory=RetouchOptions)


class Eraser(VisualBase):
    tool: Literal["ai-eraser"]
    model: Literal["local"] = "local"
    options: EraserOptions


class Translation(VisualBase):
    tool: Literal["image-translation"]
    model: Literal["cloud"]
    options: TranslationOptions


class MultiTranslation(Translation):
    tool: Literal["batch-image-translation"]
    assets: list[FileID] = Field(min_length=1, max_length=100)


class Cutout(VisualBase):
    tool: Literal["batch-image-cutout"]
    model: Literal["local"] = "local"
    assets: list[FileID] = Field(min_length=1, max_length=100)
    options: CutoutOptions = Field(default_factory=CutoutOptions)


VisualConfig = Annotated[
    Goods
    | Clothing
    | Swap
    | Poster
    | Retouch
    | Eraser
    | Translation
    | MultiTranslation
    | Cutout,
    Field(discriminator="tool"),
]
CONFIG = TypeAdapter(VisualConfig)


@dataclass(frozen=True)
class Target:
    kind: str
    label: str
    variant: int = 0
    index: int = 0
    language: str = ""


def targets(config: VisualConfig):
    if isinstance(config, Translation):
        for i in range(len(config.assets)):
            for language in config.options.targets:
                yield Target(
                    "translate", f"图{i + 1}-{language}", index=i, language=language
                )
    elif isinstance(config, Cutout):
        for i in range(len(config.assets)):
            yield Target("cutout", f"图{i + 1}-抠图", index=i)
    elif isinstance(config, Clothing):
        for kind, label in CLOTHING.items():
            if kind == "model" and config.model == "local":
                label = "模特对照" if config.references else "服装展示"
            for n in range(config.options.counts.get(kind, 0)):
                yield Target(kind, label, n)
        if config.options.aplus != "none":
            long = config.options.aplus == "long"
            yield Target("long" if long else "single", "A+长图" if long else "A+单图")
    elif isinstance(config, Swap):
        for i in range(len(config.references)):
            for n in range(config.count):
                yield Target("swap", f"参考{i + 1}-场景复刻", n, index=i)
    elif isinstance(config, (Retouch, Eraser)):
        yield Target(config.tool, "精修" if isinstance(config, Retouch) else "消除")
    else:
        for n in range(config.count):
            yield Target(
                "poster", "营销海报" if isinstance(config, Poster) else "图片创作", n
            )
