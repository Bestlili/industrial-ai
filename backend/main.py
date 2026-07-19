"""
M6 Web —— FastAPI 应用入口（Day 2 最小可联调版本）

对应 plan.md Day 2 任务 7：WebSocket 推送 detection/sensor 事件可推送
完整 REST API 见 Day 5（auth / history / report / config）

本模块提供：
  - GET  /api/health        健康检查
  - GET  /api/status        采集/推理/WS 状态
  - WS   /ws                WebSocket 推送 detection/sensor/health/agent_reply/alarm

启动：
  uvicorn backend.main:app --host 0.0.0.0 --port 8080
"""

from __future__ import annotations

import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# 将 backend/ 加入 sys.path，使 `from config import settings`、
# `from modules.m1_capture import ...` 等模块内顶层导入在
# `uvicorn backend.main:app`（项目根为 cwd）场景下也能工作
_BACKEND_DIR = str(Path(__file__).parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from config import settings
from websocket.ws_manager import ws_manager, detection_bridge, sensor_collector

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 生命周期：启动后台线程 / 绑定事件循环
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI 生命周期：启动时拉起采集/推理/传感器线程，绑定 WS 队列。"""
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger.info("==== industrial_ai 启动 ====")

    # 1. 绑定 WebSocket 队列到当前事件循环
    ws_manager.attach_loop(asyncio.get_running_loop())

    # 2. 启动传感器采集线程（约束 §9: 1s 推送）
    sensor_collector.add_listener(lambda r: ws_manager.broadcast_sensor(r))
    sensor_collector.start()

    # 3. 启动 DetectionBridge（采集 → 校验 → 推理 → 写库 → WS 推送，约束 §9: 10fps）
    detection_bridge.start()

    # 4. 启动 WebSocket 消费协程
    consumer_task = asyncio.create_task(ws_manager.consume())

    logger.info("所有后台任务已启动")
    try:
        yield
    finally:
        logger.info("==== industrial_ai 关闭 ====")
        consumer_task.cancel()
        try:
            await consumer_task
        except asyncio.CancelledError:
            pass
        detection_bridge.stop()
        sensor_collector.stop()


# ---------------------------------------------------------------------------
# FastAPI 应用
# ---------------------------------------------------------------------------

app = FastAPI(
    title="industrial_ai",
    description="边缘AI与大模型智能体的工业质检与预测性维护系统",
    version="0.2.0",
    lifespan=lifespan,
)

# CORS（开发期允许 Vite 8443 跨源）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# 健康检查 / 状态
# ---------------------------------------------------------------------------

@app.get("/api/health")
async def health() -> dict:
    return {"code": 0, "message": "ok", "data": {"status": "running"}}


@app.get("/api/status")
async def status() -> dict:
    from m1_capture import capture_manager
    from m1_inference import inference_engine

    cap_status = capture_manager.get_status()
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "capture": {
                "available": cap_status.available,
                "source_type": cap_status.source_type,
                "source_url": cap_status.source_url,
                "fps_actual": cap_status.fps_actual,
                "consecutive_failures": cap_status.consecutive_failures,
                "total_frames": cap_status.total_frames,
                "last_error": cap_status.last_error,
            },
            "inference": {
                "backend": inference_engine.backend_name,
            },
            "sensor": sensor_collector.status(),
            "websocket": ws_manager.stats(),
        },
    }


# ---------------------------------------------------------------------------
# WebSocket 端点
# ---------------------------------------------------------------------------

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    """
    前端 WebSocket 端点。
    约束 §9：detection 后端 10fps / 前端 2fps 节流（前端在 useWebSocket 实现）
    """
    await ws.accept()
    ws_manager.add_connection(ws)
    try:
        # 保持连接，被动接收广播；同时处理客户端心跳
        while True:
            msg = await ws.receive_text()
            # 简单心跳：客户端发 "ping" → 回 "pong"
            if msg == "ping":
                await ws.send_text("pong")
    except WebSocketDisconnect:
        logger.info("客户端断开 WebSocket")
    except Exception as exc:  # noqa: BLE001
        logger.warning("WebSocket 异常: %s", exc)
    finally:
        ws_manager.remove_connection(ws)


# ---------------------------------------------------------------------------
# 静态资源（前端构建产物，生产环境由 systemd 启动时挂载）
# ---------------------------------------------------------------------------

_frontend_dist = Path(__file__).parent.parent / "frontend" / "dist"
if _frontend_dist.exists():
    app.mount("/", StaticFiles(directory=str(_frontend_dist), html=True), name="frontend")
    logger.info("已挂载前端静态资源: %s", _frontend_dist)


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host=settings.web_host,
        port=settings.web_port,
        reload=settings.env == "dev",
        log_level=settings.log_level.lower(),
    )
