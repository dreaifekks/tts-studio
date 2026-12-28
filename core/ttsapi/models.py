"""对外的请求/响应模型。/openapi.json 由这些模型生成，Mac app 按它写 Swift 模型。

Canonical definitions live under ``ttsapi.schemas.*``; this module re-exports
every public symbol so ``from ttsapi.models import ...`` stays stable.
"""
from ttsapi.schemas import *
from ttsapi.schemas import __all__ as __all__
