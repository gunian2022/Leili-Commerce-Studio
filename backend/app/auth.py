from ipaddress import ip_address
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request


def loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host or "").is_loopback
    except ValueError:
        return False


def account(request: Request) -> str:
    """Single-user localhost default. Replace via dependency_overrides in the host application."""
    origin = request.headers.get("origin")
    try:
        allowed = (
            request.client
            and loopback(request.client.host)
            and loopback(request.url.hostname)
            and (not origin or loopback(urlsplit(origin).hostname))
            and request.headers.get("sec-fetch-site") != "cross-site"
        )
    except ValueError:
        allowed = False
    if not allowed:
        raise HTTPException(403, "本地工作台仅允许从本机访问")
    return "local"


def require_owner(owner: Annotated[str, Depends(account)]) -> str:
    if not isinstance(owner, str) or not owner.strip() or len(owner) > 128:
        raise HTTPException(401, "账户身份无效")
    return owner


Owner = Annotated[str, Depends(require_owner)]
