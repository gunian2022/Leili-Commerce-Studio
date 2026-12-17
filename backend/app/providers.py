"""Immutable, account-scoped AI image destinations and credentials."""

import asyncio
import base64
import io
import json
import os
import re
import socket
from ipaddress import ip_address
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, get_args

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import UniqueConstraint
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session

from .assets import inspect_image
from .auth import Owner
from .cloud import Cloud, ProviderError, SafeRetry, check_rate_limit, clean_image
from .render import Canvas
from .schemas import Body, Create, Ratio
from .storage import Database, Owned, Storage, Store, new_id, owned


class PrivateRoute(APIRoute):
    """Keep credentials out of FastAPI's validation response even when mounted elsewhere."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def validate(request: Request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(
                    422, "请检查模型名称、模型 ID、API 地址和密钥格式"
                ) from None

        return validate


router = APIRouter(prefix="/providers", route_class=PrivateRoute)
ProviderKind = Literal["openai", "gemini"]
OFFICIAL = {
    "openai": ("api.openai.com", {"/v1"}),
    "gemini": ("generativelanguage.googleapis.com", {"/v1beta", "/v1"}),
}


class Provider(Owned):
    __tablename__ = "media_providers"
    __table_args__ = (UniqueConstraint("owner", "name"),)
    name: Mapped[str]
    kind: Mapped[str]
    model: Mapped[str]
    base_url: Mapped[str]
    sealed: Mapped[bytes]

    def binding(self):
        return [self.owner, self.id, self.kind, self.model, self.base_url, self.name]


class ProviderCreate(Body):
    name: str = Field(min_length=1, max_length=40)
    kind: ProviderKind
    model: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
    base_url: str = Field(max_length=512)
    api_key: SecretStr = Field(min_length=1, max_length=2048)


class ProviderInfo(BaseModel):
    id: str
    name: str
    kind: ProviderKind
    model: str
    base_url: str


def _destination(kind: str, value: str) -> str:
    # A deliberately small URL grammar. No userinfo, ports, encoded separators,
    # IP literals, query strings, fragments, backslashes or relative segments.
    match = re.fullmatch(
        r"https://((?:[A-Za-z0-9][A-Za-z0-9-]{0,62}\.)+[A-Za-z]{2,63})"
        r"((?:/[A-Za-z0-9_-]+)*)/?",
        value,
    )
    if not match or kind not in OFFICIAL:
        raise HTTPException(
            422, "请输入 HTTPS 基础地址，仅允许域名和路径，不能包含端口、参数或凭据"
        )
    host, path = match[1].lower(), match[2]
    if host in {domain for domain, _ in OFFICIAL.values()}:
        domain, paths = OFFICIAL[kind]
        if host != domain or path not in paths:
            raise HTTPException(
                422, "请检查服务类型及 API 版本路径，无需填写具体操作地址"
            )
    elif host not in {
        s.strip().lower()
        for s in os.getenv("MEDIA_PROVIDER_ALLOWED_HOSTS", "").split(",")
    }:
        raise HTTPException(422, "该网关域名不在服务器白名单中，请联系管理员")
    return "https://" + host + path


def _cipher(store: Store, *, initialize: bool = False) -> Fernet:
    try:
        key = os.getenv("MEDIA_PROVIDER_KEY")
        if key is not None:
            return Fernet(key.encode("ascii"))
        path = store.root / ".providers.key"
        if initialize and not path.exists():
            # Publish the complete file once, including concurrent first saves.
            temp = None
            try:
                with NamedTemporaryFile(dir=store.root, delete=False) as stream:
                    temp = Path(stream.name)
                    stream.write(Fernet.generate_key())
                    stream.flush()
                    os.fsync(stream.fileno())
                path.hardlink_to(temp)
            except FileExistsError:
                pass
            finally:
                if temp:
                    temp.unlink(missing_ok=True)
        return Fernet(path.read_bytes().strip())
    except (OSError, ValueError):
        raise HTTPException(
            503, "模型主密钥不可用，请检查服务端配置及目录权限"
        ) from None


@router.get("", response_model=list[ProviderInfo])
def list_providers(db: Database, owner: Owner):
    return (
        db.query(Provider)
        .filter_by(owner=owner)
        .order_by(Provider.created_at.desc(), Provider.id)
        .all()
    )


@router.post("", response_model=ProviderInfo, status_code=201)
def create_provider(data: ProviderCreate, db: Database, store: Storage, owner: Owner):
    name = data.name.strip()
    secret = data.api_key.get_secret_value()
    if not name or not name.isprintable():
        raise HTTPException(422, "请输入有效的配置名称")
    if not re.fullmatch(r"[!-~]+", secret):
        raise HTTPException(422, "API 密钥不能包含空格、中文或换行")
    if any(secret in text for text in (name, data.model, data.base_url)):
        raise HTTPException(422, "请仅在 API 密钥栏填写密钥")
    provider = Provider(
        id=new_id(),
        owner=owner,
        name=name,
        kind=data.kind,
        model=data.model,
        base_url=_destination(data.kind, data.base_url),
    )
    # Bind ciphertext to the immutable account and destination before storage.
    cipher = _cipher(store, initialize=db.query(Provider.id).first() is None)
    provider.sealed = cipher.encrypt(json.dumps([provider.binding(), secret]).encode())
    db.add(provider)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "当前账户已使用此配置名称，请换一个名称") from None
    return provider


@router.delete("/{provider_id}")
def remove_provider(provider_id: str, db: Database, owner: Owner):
    db.delete(owned(db, Provider, owner, provider_id))
    db.commit()
    return {"deleted": True}


def resolve_provider(
    db: Session,
    store: Store,
    owner: str,
    provider_id: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
):
    provider = owned(db, Provider, owner, provider_id)
    _destination(provider.kind, provider.base_url)
    try:
        binding, secret = json.loads(_cipher(store).decrypt(provider.sealed))
        if binding != provider.binding():
            raise InvalidToken
    except (InvalidToken, ValueError, TypeError):
        raise HTTPException(
            503, "模型配置无法解密，请检查主密钥或重新添加配置"
        ) from None
    if transport is None:
        transport = getattr(store, "provider_transport", None)
    return ImageProvider(provider, secret, transport)


@router.post("/{provider_id}/test")
def probe_provider(provider_id: str, db: Database, store: Storage, owner: Owner):
    provider = resolve_provider(db, store, owner, provider_id)
    db.close()
    try:
        provider.probe()
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from None
    return {"ok": True}


class PublicTransport(httpx.AsyncHTTPTransport):
    """Connect only to an address we checked. Keep the original TLS name and Host."""

    async def handle_async_request(self, request: httpx.Request):
        host = request.url.host
        records = await asyncio.get_running_loop().getaddrinfo(
            host, 443, type=socket.SOCK_STREAM
        )
        addresses = [ip_address(record[4][0]) for record in records]
        if not addresses or any(
            not addr.is_global or addr.is_multicast for addr in addresses
        ):
            raise ProviderError("服务地址未解析到受支持的公网 IP，请检查网关设置")
        request.extensions["sni_hostname"] = host
        request.url = request.url.copy_with(host=str(addresses[0]))
        return await super().handle_async_request(request)


class ImageProvider(Cloud):
    images = True
    text = False

    def __init__(
        self,
        provider: Provider,
        secret: str,
        transport: httpx.AsyncBaseTransport | None,
    ):
        self.url = provider.base_url
        self.kind = provider.kind
        self.image_model = provider.model
        self._key = SecretStr(secret)
        self.transport = transport

    def _post(self, path, *, key=None, **kwargs):
        return self._send("POST", path, key=key, **kwargs)

    def _send(self, method, path, *, key=None, **kwargs):
        probing = method == "GET"
        headers = {"Accept-Encoding": "identity"}
        if self.kind == "openai":
            headers["Authorization"] = "Bearer " + self._key.get_secret_value()
            if key:
                headers["Idempotency-Key"] = key
        else:
            headers["x-goog-api-key"] = self._key.get_secret_value()
        try:
            return asyncio.run(self._exchange(method, path, headers, **kwargs))
        except (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.PoolTimeout,
            socket.gaierror,
        ):
            raise SafeRetry("无法建立模型连接，未发送请求") from None
        except (TimeoutError, httpx.TimeoutException):
            message = (
                "查询超时，请检查网络"
                if probing
                else "模型请求超时，请核对服务商记录，系统不会自动重发"
            )
        except (OSError, httpx.HTTPError, httpx.InvalidURL, ValueError, RecursionError):
            message = (
                "模型查询失败，请检查 API 地址、密钥和模型查询权限"
                if probing
                else "模型请求未完成，请核对服务商记录和模型配置，系统不会自动重发"
            )
        raise ProviderError(message) from None

    async def _exchange(self, method, path, headers, **kwargs):
        seconds = 15 if method == "GET" else self.image_timeout
        limit = 1024**2 if method == "GET" else 32 * 1024**2
        async with (
            asyncio.timeout(seconds),
            httpx.AsyncClient(
                transport=self.transport or PublicTransport(trust_env=False, retries=0),
                trust_env=False,
                follow_redirects=False,
                timeout=httpx.Timeout(seconds, connect=10),
            ) as client,
            client.stream(
                method, self.url + path, headers=headers, **kwargs
            ) as response,
        ):
            if method == "GET" and response.status_code in (401, 403):
                raise ProviderError("模型查询未获授权，请检查 API 密钥及查询权限")
            if method == "GET" and response.status_code == 404:
                raise ProviderError(
                    "未找到模型，请检查模型 ID 或网关是否提供模型查询接口"
                )
            if method == "POST":
                check_rate_limit(response)
            response.raise_for_status()
            if (
                response.headers.get("Content-Encoding", "identity").strip().lower()
                != "identity"
            ):
                raise ProviderError("模型服务返回了不支持的响应编码")
            data = bytearray()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > limit:
                    raise ProviderError("模型服务响应过大")
                data.extend(chunk)
            return json.loads(data)

    def probe(self):
        result = self._send("GET", "/models/" + self.image_model)
        field, expected = (
            ("id", self.image_model)
            if self.kind == "openai"
            else ("name", "models/" + self.image_model)
        )
        if not isinstance(result, dict) or result.get(field) != expected:
            raise ProviderError("未返回匹配的模型信息，请检查模型 ID 和网关的查询接口")

    def edit(self, config: Create, photos: list[Path], target: Canvas, key: str):
        if self.kind == "openai":
            return super().edit(config, photos, target, key)
        w, h = target.size

        def distance(ratio: str) -> float:
            x, y = map(int, ratio.split(":"))
            return abs(x / y - w / h)

        prompt = (
            "根据上传的参考图生成一张电商商品图，保持商品外形、颜色、数量和标志。"
            "不得编造参数、卖点或对比结论。white 表示纯白无字背景，size 仅使用提供的尺寸。"
            f"类型 {target.kind}，模块 {target.module or ''}，第 {target.variant + 1} 款，画布 {w}×{h}。"
            f"版式 {config.settings.layouts.get(target.kind, '智能布局')}。"
            f"品牌风格与投放信息 {config.brand.model_dump_json()}。"
            f"商品信息 {config.description}。尺寸 {config.dimensions}"
        )
        parts = [{"text": prompt}]
        for photo in photos:
            data = base64.b64encode(clean_image(photo, 1536)).decode("ascii")
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": data}})
        result = self._post(
            f"/models/{self.image_model}:generateContent",
            json={
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {
                    "responseModalities": ["TEXT", "IMAGE"],
                    "imageConfig": {"aspectRatio": min(get_args(Ratio), key=distance)},
                },
            },
        )
        try:
            for part in result["candidates"][0]["content"]["parts"]:
                if (
                    not isinstance(part, dict)
                    or part.get("thought")
                    or "inlineData" not in part
                ):
                    continue
                raw = base64.b64decode(part["inlineData"]["data"], validate=True)
                inspect_image(raw)
                with Image.open(io.BytesIO(raw)) as image:
                    return ImageOps.pad(
                        image.convert("RGB"),
                        target.size,
                        Image.Resampling.LANCZOS,
                        color="white",
                    )
        except (
            KeyError,
            IndexError,
            TypeError,
            OSError,
            ValueError,
            SyntaxError,
            Image.DecompressionBombError,
        ):
            pass
        raise ProviderError(
            "Gemini 未返回有效图片，请检查模型是否支持 inlineData 生图并核对用量"
        )
