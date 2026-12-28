"""型号来自部署许可清单。探测只访问同一回环服务，不发送凭据或执行推理。"""

import os
import re
from dataclasses import dataclass

import httpx

from learning.providers.chat import Chat
from learning.providers.remote import ProviderError


def _model_id(name: str) -> bool:
    return (
        len(name) <= 200
        and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*(/[A-Za-z0-9][A-Za-z0-9_.:-]*)*", name))
        and not name.lower().startswith(("sk-", "ghp_", "github_pat_"))
    )


@dataclass(frozen=True)
class Deployment:
    approved: tuple[str, ...] = ()
    catalog: str | None = None

    @property
    def default(self) -> str | None:
        return self.approved[0] if self.approved else None

    def available(self) -> list[str]:
        if not self.catalog:
            return []
        try:
            with httpx.Client(timeout=1.0, trust_env=False, follow_redirects=False) as client:
                response = client.get(self.catalog)
                response.raise_for_status()
                data = response.json()["data"]
            if not isinstance(data, list):
                return []
            ids = {
                item["id"] for item in data if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
            return [name for name in self.approved if name in ids]
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, TypeError, KeyError):
            return []


def deployment(provider: Chat | None = None) -> Deployment:
    """沿用已装配的对话出口。没有本机清单时只保留原部署的获准默认值。"""
    provider = provider or Chat.from_env()
    if not _model_id(provider.model):
        return Deployment()
    endpoint = provider.endpoint
    try:
        endpoint.validate()
        if not endpoint.local:
            return Deployment((provider.model,))
    except ProviderError:
        return Deployment()
    extra = os.getenv("MP_LLM_MODELS", "").split(",")
    names = (provider.model, *(name.strip() for name in extra))
    catalog = endpoint.url.removesuffix("/chat/completions") + "/models"
    return Deployment(tuple(dict.fromkeys(name for name in names if _model_id(name))), catalog)
