"""
云端 FastAPI 入口 (边云协同架构 B)

跑在电脑上，端口 8081。提供：
  - POST /api/agent/chat       Agent 问答（调 Qwen-Max，5s 超时进降级）
  - GET  /api/agent/traces     查询决策链 trace
  - POST /api/report/generate  生成维护报告
  - GET  /api/edge/status      透传边缘端状态
  - GET  /api/edge/sensor      透传边缘端最新传感器
  - GET  /api/health           云端自身健康检查
  - 挂载 frontend/dist 静态资源（生产）

启动：
  uvicorn cloud.main:app --host 0.0.0.0 --port 8081
"""

from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# 将 cloud/ 加入 sys.path，使 `from config import cloud_settings` 在
# `uvicorn cloud.main:app`（项目根为 cwd）场景下也能工作
_CLOUD_DIR = str(Path(__file__).parent)
if _CLOUD_DIR not in sys.path:
    sys.path.insert(0, _CLOUD_DIR)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from config import cloud_settings
from cloud import edge_client

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 生命周期
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(
        level=cloud_settings.log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger.info("==== industrial_ai 云端启动 ====")
    logger.info("边缘端地址: %s", cloud_settings.edge_base_url)

    # 探测边缘端可达性
    ok = await edge_client.ping_edge()
    if ok:
        logger.info("边缘端可达")
    else:
        logger.warning("边缘端不可达，Agent 工具调用将失败 — 请检查 Jetson 是否启动 backend")

    # 初始化云端 SQLite（agent_traces）
    try:
        from cloud.modules.m4_trace import init_cloud_db
        init_cloud_db()
    except Exception as exc:  # noqa: BLE001
        logger.warning("云端 DB 初始化失败（Day3 补齐）: %s", exc)

    yield
    logger.info("==== industrial_ai 云端关闭 ====")


# ---------------------------------------------------------------------------
# FastAPI 应用
# ---------------------------------------------------------------------------

app = FastAPI(
    title="industrial_ai-cloud",
    description="边云协同架构 - 云端服务 (LLM Agent + 前端托管)",
    version="0.3.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# 云端自身健康
# ---------------------------------------------------------------------------

@app.get("/api/health")
async def health() -> dict:
    return {"code": 0, "message": "ok", "data": {"status": "cloud_running"}}


# ---------------------------------------------------------------------------
# 边缘端透传（前端可直接调云端，云端转发到边缘端）
# ---------------------------------------------------------------------------

@app.get("/api/edge/status")
async def edge_status() -> dict:
    try:
        data = await edge_client.get_status()
        return {"code": 0, "message": "ok", "data": data}
    except Exception as exc:  # noqa: BLE001
        return {"code": 1, "message": f"边缘端不可达: {exc}", "data": None}


@app.get("/api/edge/sensor")
async def edge_sensor() -> dict:
    try:
        data = await edge_client.get_sensor_latest()
        return {"code": 0, "message": "ok", "data": data}
    except Exception as exc:  # noqa: BLE001
        return {"code": 1, "message": f"边缘端不可达: {exc}", "data": None}


@app.get("/api/edge/detection")
async def edge_detection() -> dict:
    try:
        data = await edge_client.get_detection_latest()
        return {"code": 0, "message": "ok", "data": data}
    except Exception as exc:  # noqa: BLE001
        return {"code": 1, "message": f"边缘端不可达: {exc}", "data": None}


@app.get("/api/edge/health")
async def edge_health() -> dict:
    try:
        data = await edge_client.get_health_latest()
        return {"code": 0, "message": "ok", "data": data}
    except Exception as exc:  # noqa: BLE001
        return {"code": 1, "message": f"边缘端不可达: {exc}", "data": None}


# ---------------------------------------------------------------------------
# Agent 问答 (Day 3 完整实现)
# ---------------------------------------------------------------------------

@app.post("/api/agent/chat")
async def agent_chat(body: dict) -> dict:
    """
    Agent 问答入口。body: {"query": "...", "session_id": "..."}
    Day 3 接入完整 LangGraph 状态机 + 降级模式。
    """
    from cloud.modules.m4_agent import run_agent

    query = body.get("query", "").strip()
    session_id = body.get("session_id", "default")
    if not query:
        return {"code": 1, "message": "query 不能为空", "data": None}

    try:
        state = await run_agent(session_id, query)
        return {
            "code": 0,
            "message": "ok",
            "data": {
                "session_id": state.get("session_id"),
                "final_reply": state.get("final_reply"),
                "degraded": state.get("degraded", False),
                "llm_available": state.get("llm_available", False),
                "tools_called": state.get("planned_tools", []),
                "tool_results": state.get("tool_results", []),
                "actions": state.get("actions", []),
                "duration_ms": state.get("duration_ms", 0),
            },
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("agent_chat 异常")
        return {"code": 1, "message": f"Agent 执行失败: {exc}", "data": None}


@app.get("/api/agent/traces")
async def agent_traces(limit: int = 20) -> dict:
    """查询决策链 trace。Day 3 实现。"""
    try:
        from cloud.modules.m4_trace import query_traces
        rows = query_traces(limit=limit)
        return {"code": 0, "message": "ok", "data": rows}
    except Exception as exc:  # noqa: BLE001
        return {"code": 1, "message": f"trace 查询失败: {exc}", "data": []}


# ---------------------------------------------------------------------------
# 报告生成 (Day 3/5 实现)
# ---------------------------------------------------------------------------

@app.post("/api/report/generate")
async def report_generate(body: dict) -> dict:
    """生成维护报告。body: {"period": "daily|weekly"}"""
    from cloud.modules.m4_agent import generate_report
    period = body.get("period", "daily")
    try:
        result = await generate_report(period)
        return {"code": 0, "message": "ok", "data": result}
    except Exception as exc:  # noqa: BLE001
        logger.exception("report_generate 异常")
        return {"code": 1, "message": f"报告生成失败: {exc}", "data": None}


# ---------------------------------------------------------------------------
# 风扇控制透传（前端调云端，云端转发到边缘端）
# ---------------------------------------------------------------------------

@app.post("/api/control/fan")
async def control_fan(body: dict) -> dict:
    """body: {"action": "on|off", "source": "agent|user"}"""
    action = body.get("action", "off")
    source = body.get("source", "agent")
    try:
        data = await edge_client.post_fan(action, source=source)
        return {"code": 0, "message": "ok", "data": data}
    except Exception as exc:  # noqa: BLE001
        return {"code": 1, "message": f"边缘端控制失败: {exc}", "data": None}


# ---------------------------------------------------------------------------
# 静态资源（前端构建产物）
# ---------------------------------------------------------------------------

if cloud_settings.frontend_dist and Path(cloud_settings.frontend_dist).exists():
    app.mount("/", StaticFiles(directory=cloud_settings.frontend_dist, html=True), name="frontend")
    logger.info("已挂载前端静态资源: %s", cloud_settings.frontend_dist)


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "cloud.main:app",
        host=cloud_settings.cloud_host,
        port=cloud_settings.cloud_port,
        reload=cloud_settings.env == "dev",
        log_level=cloud_settings.log_level.lower(),
    )
