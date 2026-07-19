"""
边缘端 HTTP 客户端 (边云协同架构 B)

云端通过此模块调用边缘端 (Jetson) 的 REST API 拿数据。
**不直接 import backend.* 模块**，跨边界只走 HTTP。

约束 §3.2：M4 Agent → M1/M2/M3/M5 允许；反向禁止。
在 B 架构下，M4 在云端，M1/M2/M3/M5 在边缘端，通过 HTTP 调用。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

from cloud.config import cloud_settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 单例 client（可复用连接池）
# ---------------------------------------------------------------------------

def _client() -> httpx.AsyncClient:
    """每次返回一个新的 AsyncClient（FastAPI 异步上下文）。
    如需连接池复用，可改为全局单例 + lifespan 管理。"""
    return httpx.AsyncClient(
        base_url=cloud_settings.edge_base_url,
        timeout=cloud_settings.edge_timeout_s,
    )


# ---------------------------------------------------------------------------
# 传感器 (M2)
# ---------------------------------------------------------------------------

async def get_sensor_latest() -> dict[str, Any]:
    """获取最新传感器读数。对应边缘端 GET /api/sensor/latest。"""
    async with _client() as c:
        r = await c.get("/api/sensor/latest")
        r.raise_for_status()
        payload = r.json()
        return payload.get("data", payload)


# ---------------------------------------------------------------------------
# 检测 (M1)
# ---------------------------------------------------------------------------

async def get_detection_latest() -> dict[str, Any]:
    """获取最新一帧检测结果。对应边缘端 GET /api/detection/latest。"""
    async with _client() as c:
        r = await c.get("/api/detection/latest")
        r.raise_for_status()
        payload = r.json()
        return payload.get("data", payload)


async def get_detection_summary(window: str = "last_1h") -> dict[str, Any]:
    """查询时间窗口内的缺陷统计。对应边缘端 GET /api/detection/summary?window=。"""
    async with _client() as c:
        r = await c.get("/api/detection/summary", params={"window": window})
        r.raise_for_status()
        payload = r.json()
        return payload.get("data", payload)


# ---------------------------------------------------------------------------
# 健康评分 (M3)
# ---------------------------------------------------------------------------

async def get_health_latest() -> dict[str, Any]:
    """获取最新健康评分。对应边缘端 GET /api/health/latest。"""
    async with _client() as c:
        r = await c.get("/api/health/latest")
        r.raise_for_status()
        payload = r.json()
        return payload.get("data", payload)


# ---------------------------------------------------------------------------
# 控制 (M5)
# ---------------------------------------------------------------------------

async def post_fan(action: str, source: str = "agent") -> dict[str, Any]:
    """控制风扇开关。对应边缘端 POST /api/control/fan。
    action: "on" / "off"
    source: "agent" / "rule_engine" / "user"
    """
    async with _client() as c:
        r = await c.post("/api/control/fan", json={"action": action, "source": source})
        r.raise_for_status()
        payload = r.json()
        return payload.get("data", payload)


# ---------------------------------------------------------------------------
# 状态
# ---------------------------------------------------------------------------

async def get_status() -> dict[str, Any]:
    """获取边缘端整体状态。对应边缘端 GET /api/status。"""
    async with _client() as c:
        r = await c.get("/api/status")
        r.raise_for_status()
        payload = r.json()
        return payload.get("data", payload)


async def ping_edge() -> bool:
    """健康探测，返回 True/False。"""
    try:
        async with _client() as c:
            r = await c.get("/api/health", timeout=2.0)
            return r.status_code == 200
    except Exception as exc:  # noqa: BLE001
        logger.debug("ping_edge 失败: %s", exc)
        return False


# ---------------------------------------------------------------------------
# CLI 自测
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import asyncio
    import json

    async def _test() -> None:
        logging.basicConfig(level=logging.INFO)
        ok = await ping_edge()
        print(f"边缘端可达: {ok}")
        if ok:
            print("status:", json.dumps(await get_status(), ensure_ascii=False, indent=2))
            try:
                print("sensor:", json.dumps(await get_sensor_latest(), ensure_ascii=False, indent=2))
            except Exception as e:
                print("sensor 不可用:", e)

    asyncio.run(_test())
