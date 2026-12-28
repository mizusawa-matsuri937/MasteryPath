"""管理员配置 API，以及登录、判分、教练、模型请求和资料索引共用的配置读口。"""

from .configuration import chat, index_options, values
from .routes import router

__all__ = ["chat", "index_options", "router", "values"]
