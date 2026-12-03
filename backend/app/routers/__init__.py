"""业务路由汇总：固定路径的跨模块/档案库路由先于通用资源路由注册。"""
from __future__ import annotations

from app.routers import archives, resource

# 顺序即注册顺序：更具体的固定路径必须在通用 /api/{module}/{entry_id} 之前。
ROUTERS = [archives, resource]
