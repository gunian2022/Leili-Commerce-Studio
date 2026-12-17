"""Local writing aids and explicitly selected text provider adapters."""

import re
from collections import Counter

from fastapi import HTTPException

from .cloud import ProviderError
from .providers import resolve_provider

PROMPTS = {
    "copy": "针对目标平台生成标题、五点描述与关键词。竞品只用于措辞对照，不引用其事实。",
    "selling": "提炼商品卖点，去除重复与含糊表述，按关键词相关度排列，保留原有数字与单位。",
    "listing": "诊断 Amazon Listing 的语法、关键词覆盖与结构。给出编辑评分、评分理由与建议标题，不冒充平台分。",
    "translate": "翻译正文，只输出译文，保留格式、品牌、型号和数值。",
    "chat": "作为电商文案编辑，结合前文回应本次请求。",
    "agent": "只输出适合交给创作工具的中文提示词，包含画面内容、光线和构图。视频补充镜头变化。限定 1500 字。",
}
INTENTS = {"image": "商品图", "set": "电商套图", "video": "视频"}
STRATEGIES = {"balanced": "自然表达", "search": "关键词优先", "brief": "短句精简"}


def remote(p, turns, db, store, owner, default):
    if not p.consent:
        raise HTTPException(422, "请确认发送所填文字到选定服务商")
    if p.engine == "cloud":
        if not default.text:
            raise HTTPException(503, "未设置默认文案模型")
        provider, kind, model = default, "openai", default.text_model
    else:
        provider = resolve_provider(db, store, owner, p.engine)
        kind, model = provider.kind, provider.image_model
        provider.image_timeout = 60
    db.close()
    guide = PROMPTS[p.tool] + " 仅基于输入资料，不虚构事实、认证、价格或效果。"
    if p.tool == "agent":
        guide += "目标：" + INTENTS[p.intent]
    if p.tool == "copy":
        guide += "表达策略：" + STRATEGIES[p.strategy]
    data = p.model_dump_json(
        include={
            "body",
            "language",
            "source",
            "keywords",
            "title",
            "platform",
            "competitors",
            "instructions",
            "strategy",
        }
    )
    messages = []
    for turn in turns[-6:]:
        messages.extend(
            [
                {"role": "user", "content": turn["prompt"]},
                {"role": "assistant", "content": turn["answer"]},
            ]
        )
    messages.append({"role": "user", "content": data})
    try:
        if kind == "openai":
            obj = provider._post(
                "/chat/completions",
                json={
                    "model": model,
                    "messages": [{"role": "system", "content": guide}, *messages],
                },
            )
            text = obj["choices"][0]["message"]["content"]
        else:
            contents = [
                {
                    "role": "user" if m["role"] == "user" else "model",
                    "parts": [{"text": m["content"]}],
                }
                for m in messages
            ]
            obj = provider._post(
                f"/models/{model}:generateContent",
                json={
                    "systemInstruction": {"parts": [{"text": guide}]},
                    "contents": contents,
                },
            )
            text = "\n".join(
                part["text"]
                for part in obj["candidates"][0]["content"]["parts"]
                if "text" in part and not part.get("thought")
            )
        if not isinstance(text, str) or not text.strip() or len(text) > 20000:
            raise ValueError
        return {
            "text": text.strip(),
            "notes": f"{model} · 云端结果，请核对数字、术语与商品事实。",
        }
    except (
        ProviderError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        RecursionError,
    ):
        raise HTTPException(
            502, "未取得有效文案，请检查模型的文本能力和用量。系统未自动重试。"
        ) from None


WORDS = {
    "不锈钢": "stainless steel",
    "保温杯": "insulated tumbler",
    "随行杯": "travel mug",
    "水杯": "cup",
    "水瓶": "water bottle",
    "背包": "backpack",
    "背带": "strap",
    "手提包": "tote bag",
    "购物袋": "shopping bag",
    "收纳袋": "storage bag",
    "收纳盒": "storage box",
    "手机壳": "phone case",
    "无线耳机": "wireless headphones",
    "台灯": "desk lamp",
    "充电器": "charger",
    "数据线": "cable",
    "键盘": "keyboard",
    "鼠标": "mouse",
    "毛巾": "towel",
    "跑鞋": "running shoes",
    "运动鞋": "sneakers",
    "短袖": "short sleeve",
    "长袖": "long sleeve",
    "连衣裙": "dress",
    "棉": "cotton",
    "玻璃": "glass",
    "硅胶": "silicone",
    "皮革": "leather",
    "木质": "wooden",
    "塑料": "plastic",
    "陶瓷": "ceramic",
    "防水": "waterproof",
    "防漏": "leakproof",
    "双层": "double wall",
    "可折叠": "foldable",
    "可调节": "adjustable",
    "可重复使用": "reusable",
    "便携": "portable",
    "轻便": "lightweight",
    "轻量": "lightweight",
    "柔软": "soft",
    "透气": "breathable",
    "通勤": "commuting",
    "旅行": "travel",
    "户外": "outdoor",
    "办公室": "office",
    "家用": "home use",
    "黑色": "black",
    "白色": "white",
    "蓝色": "blue",
    "绿色": "green",
    "红色": "red",
    "粉色": "pink",
    "灰色": "gray",
    "黄色": "yellow",
    "透明": "transparent",
    "颜色": "color",
    "材质": "material",
    "容量": "capacity",
    "尺寸": "size",
    "重量": "weight",
    "包装": "packaging",
    "型号": "model",
    "商品名称": "product name",
    "使用说明": "instructions",
    "毫升": "ml",
    "厘米": "cm",
    "千克": "kg",
    "你好": "hello",
    "谢谢": "thank you",
}
REVERSE = {v: k for k, v in WORDS.items()}
ZH = re.compile("|".join(sorted(WORDS, key=len, reverse=True)))
EN = re.compile(
    r"(?<![a-z])(?:" + "|".join(sorted(REVERSE, key=len, reverse=True)) + r")(?![a-z])",
    re.IGNORECASE | re.ASCII,
)


def translate(text, target):
    if target == "英语":
        return re.sub(
            r"[ \t]+", " ", ZH.sub(lambda m: " " + WORDS[m[0]] + " ", text)
        ).strip()
    return EN.sub(lambda m: REVERSE[m[0].lower()], text)


def parts(s):
    return list(
        dict.fromkeys(x.strip() for x in re.split(r"[,，、|;；\n]+", s) if x.strip())
    )


def points(s):
    return list(
        dict.fromkeys(
            y
            for line in re.split("[\n；;。]+", s)
            if (
                y := re.sub(
                    r"^\s*(?:[-•·*]\s+|\d{1,2}(?:[、)]|\.(?!\d))\s*)", "", line
                ).strip()
            )
        )
    )


def mark_terms(s):
    values = parts(s)
    if not values or len(values) > 300 or any(len(x) > 100 for x in values):
        raise HTTPException(422, "请提供 1–300 个参考词，每个词最多 100 字")
    return values


def diagnosis(p):
    lines = [line.strip() for line in p.body.splitlines() if line.strip()]
    title = lines[0]
    tokens = re.findall(r"[a-zA-Z]{3,}", p.body.lower())
    common = ", ".join(f"{word} × {n}" for word, n in Counter(tokens).most_common(5))
    missing = [kw for kw in parts(p.keywords) if kw.casefold() not in p.body.casefold()]
    fixed = re.sub(r"\b(\w+)(?:\s+\1\b)+", r"\1", title, flags=re.IGNORECASE)
    fixed = re.sub(r"\s+", " ", fixed).strip("!！ ")
    checks = [
        (8 <= len(title) <= 150, "建议标题控制在 8–150 字"),
        (len(lines) >= 3, "补充分行卖点"),
        (bool(re.search(r"\d", p.body)), "补充可核实的规格数字"),
        (
            title == fixed and not re.search(r"[!！?？]{2}", p.body),
            "去除重复词、冗余空格或感叹号",
        ),
        (not missing, "核对缺失关键词，符合事实时再补入"),
    ]
    issues = [label for ok, label in checks if not ok]
    score = 100 - len(issues) * 20
    if p.language == "英语":
        tips = [
            "Aim for an 8–150 character title",
            "Split features into lines",
            "Add verified figures",
            "Check repeated words, spaces and punctuation",
            "Review missing keywords",
        ]
        return (
            f"Editorial score {score}/100\n"
            + "\n".join(
                tip for (ok, _), tip in zip(checks, tips, strict=True) if not ok
            )
            + f"\nMissing keywords: {', '.join(missing) or '—'}\nTop words: {common or '—'}\nTitle: {fixed[:150]}"
        )
    return (
        f"编辑评分 {score}/100\n"
        + ("\n".join("· " + i for i in issues) or "基本结构完整")
        + f"\n缺失关键词　{'、'.join(missing) or '无'}\n英文高频词　{common or '无'}\n建议标题　{fixed[:150]}"
    )


def draft(p):
    keys = parts(p.keywords)
    bullets = points(p.body)
    if not p.title.strip() and not bullets:
        raise HTTPException(422, "请提供有效的商品或卖点信息")
    title = p.title.strip() or bullets[0]
    if p.strategy == "search" or p.tool == "selling":
        bullets.sort(key=lambda x: -sum(k.casefold() in x.casefold() for k in keys))
    if p.tool != "selling":
        bullets = [x for x in bullets if x != title]
    if p.strategy == "brief" or "精简" in p.instructions:
        bullets = [re.split(r"[，,](?!\d)", x, maxsplit=1)[0] or x for x in bullets[:3]]
    if p.tool == "selling":
        return "\n".join(f"{n}. {x}" for n, x in enumerate(bullets[:5], 1))
    en = p.language == "英语"
    if p.platform in ("TikTok", "Instagram", "Facebook", "小红书"):
        return "\n".join(
            [
                title,
                *bullets[:3],
                " ".join("#" + re.sub(r"\s+", "", k) for k in keys[:8]),
            ]
        ).strip()
    extra = [k for k in keys if k.casefold() not in title.casefold()]
    if p.strategy == "search" and extra:
        title += " · " + " / ".join(extra[:2])
    lines = [
        ("Title   " if en else "标题　") + title,
        *["• " + x for x in bullets[:5] if x != title],
    ]
    if keys:
        lines.append(("Keywords   " if en else "关键词　") + " / ".join(keys))
    return "\n".join(lines)


def local(p, turns):
    if p.tool == "translate":
        source = (
            p.source
            if p.source != "自动识别"
            else ("中文" if re.search("[一-龥]", p.body) else "英语或其他")
        )
        text = translate(p.body, p.language)
        return {
            "text": text,
            "notes": f"原文 {source} · 本地仅替换常用商品术语，未匹配部分保留原文。完整句子请选云端模型。",
        }
    if p.tool == "listing":
        return {
            "text": diagnosis(p),
            "notes": "Amazon · 本地检查标题长度、分行、数字、重复词与标点、关键词覆盖，每项 20 分。语法深查请选云端。",
        }
    if p.tool in ("chat", "agent"):
        prompts = [t["prompt"] for t in turns[-2:]] + [p.body]
        if p.tool == "agent":
            action = {
                "image": "商品居中，主体轮廓清晰，背景留出文案区。",
                "set": "按白底全貌、使用场景、功能特写、工艺细节依次呈现，同组统一色温与角度。",
                "video": "镜头从全景缓慢推进，切到使用动作与细节特写，最后定格商品全貌。",
            }[p.intent]
            return {
                "text": "；".join(prompt[:500] for prompt in prompts[:-1])
                + ("；" if turns else "")
                + p.body[:1500]
                + "\n"
                + action
                + "侧面柔光，保留商品原色、形状与标识，只展示已提供的参数。"
            }
        topic = "；".join(
            filter(
                None,
                [
                    re.sub(
                        r"^\s*(?:翻译|整理卖点|诊断标题|精简标题)[：: ]*", "", x
                    ).strip()
                    for x in prompts
                ],
            )
        )
        if not topic:
            return {"text": "请补充商品标题、卖点或要翻译的商品文字。"}
        if "诊断" in p.body:
            return {
                "text": diagnosis(
                    p.model_copy(update={"body": topic.replace("；", "\n")})
                )
            }
        if "翻译" in p.body:
            return {
                "text": translate(
                    topic, "英语" if re.search("[一-龥]", topic) else "中文"
                ),
                "notes": "仅替换已知商品术语。",
            }
        return {
            "text": draft(p.model_copy(update={"title": "", "body": topic}))
            + "\n\n可继续补充目标人群、使用场景或实测规格。",
            "notes": "本地根据最近两轮需求整理商品要点。开放问答请选云端。",
        }
    notes = ["本地基于输入原文整理，保留商品名称与事实，请核对后使用。"]
    if p.competitors:
        words = Counter(re.findall(r"[a-zA-Z]{3,}", " ".join(p.competitors).lower()))
        notes.append(
            "竞品英文高频词（仅供对照）　"
            + ("、".join(k for k, _ in words.most_common(8)) or "无")
        )
    if p.instructions:
        notes.append("附加要求请人工核对，本地仅识别“精简”。")
    return {"text": draft(p), "notes": "\n".join(notes)}
