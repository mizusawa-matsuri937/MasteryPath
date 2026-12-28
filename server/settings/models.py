"""仅向已启用的 DeepSeek 官方清单查询型号，设置页不执行推理。"""

import os
import re
from dataclasses import dataclass, field

import httpx

from learning.providers.chat import Chat
from learning.providers.remote import Endpoint, ProviderError

# 不从任意部署地址拼接凭据请求，也不会采用服务返回的地址。
_CATALOGS = {
    "https://api.deepseek.com/chat/completions": "https://api.deepseek.com/models",
    "https://api.deepseek.com/v1/chat/completions": "https://api.deepseek.com/v1/models",
}


def _model_id(name: str) -> bool:
    return (
        len(name) <= 200
        and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*(/[A-Za-z0-9][A-Za-z0-9_.:-]*)*", name))
        and not name.lower().startswith(("sk-", "ghp_", "github_pat_"))
    )


@dataclass(frozen=True)
class Deployment:
    approved: tuple[str, ...] = ()
    _endpoint: Endpoint | None = field(default=None, repr=False)

    @property
    def default(self) -> str | None:
        return self.approved[0] if self.approved else None

    def available(self) -> list[str]:
        endpoint = self._endpoint
        if endpoint is None or not endpoint.remote_enabled:
            return []
        catalog = _CATALOGS.get(endpoint.url)
        if not catalog:
            return []
        try:
            # 共用部署的受控凭据及代理策略，认证请求不带用户数据，不跟随重定向。
            with endpoint.client(timeout=2.0) as client:
                response = client.get(catalog, follow_redirects=False)
                if response.status_code != 200:
                    return []
                payload = response.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, list):
                return []
            ids = {
                item["id"] for item in data if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
            return [name for name in self.approved if name in ids]
        except (
            ProviderError,
            httpx.HTTPError,
            httpx.InvalidURL,
            OSError,
            ValueError,
            RecursionError,
        ):
            # 外部正文、异常消息及请求头均不进入错误体、日志或审计。
            return []


def deployment(provider: Chat | None = None) -> Deployment:
    """已显式配置的其他兼容服务保留其默认项，不向这些地址发送清单请求。"""
    provider = provider or Chat.from_env()
    if not _model_id(provider.model):
        return Deployment()
    endpoint = provider.endpoint
    try:
        endpoint.validate()
    except ProviderError:
        return Deployment()
    if endpoint.url not in _CATALOGS:
        return Deployment((provider.model,))
    extra = os.getenv("MP_LLM_MODELS", "").split(",")
    names = (provider.model, *(name.strip() for name in extra))
    return Deployment(tuple(dict.fromkeys(name for name in names if _model_id(name))), endpoint)
