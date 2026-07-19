"""
M6 Web —— 边缘端 FastAPI 应用入口（边云协同架构 B - 边缘端）

跑在 Jetson 上，端口 8080。提供：
  - GET  /api/health              健康检查
  - GET  /api/status              采集/推理/WS 状态
  - GET  /api/sensor/latest       最新传感器读数 (云端调)
  - GET  /api/detection/latest    最新一帧检测结果 (云端调)
  - GET  /api/health/latest       最新健康评分 (云端调, Day3)
  - POST /api/control/fan         风扇控制 (云端/规则引擎调, Day4)
  - WS   /ws                      WebSocket 推送 detection/sensor/health/agent_reply/alarm

LLM Agent (M4) 已迁移至云端 cloud/，边缘端不再依赖 dashscope/langgraph，
断网仍可独立工作（约束 §4.2）。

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
    """FastAPI 生命周期：启动时拉起采集/推理/传感器/健康评分线程，绑定 WS 队列。"""
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger.info("==== industrial_ai 边缘端启动 ====")

    # 0. 初始化数据库（静态表 + 今日分表）
    from db import init_db
    try:
        init_db()
    except Exception as exc:  # noqa: BLE001
        logger.warning("DB 初始化失败（可能已存在）: %s", exc)

    # 1. 绑定 WebSocket 队列到当前事件循环
    ws_manager.attach_loop(asyncio.get_running_loop())

    # 2. 启动传感器采集线程（约束 §9: 1s 推送）
    sensor_collector.add_listener(lambda r: ws_manager.broadcast_sensor(r))
    sensor_collector.start()

    # 3. 启动 DetectionBridge（采集 → 校验 → 推理 → 写库 → WS 推送，约束 §9: 10fps）
    detection_bridge.start()

    # 4. 启动 HealthBridge（健康评分 60s + WS 推送，约束 §9）
    try:
        from modules.m3_health import health_bridge
        health_bridge.start()
    except Exception as exc:  # noqa: BLE001
        logger.warning("HealthBridge 启动失败: %s", exc)

    # 5. 启动 RuleEngine（规则引擎兜底，约束 §4.2 安全回路不依赖 LLM/网络）
    try:
        from modules.m0_rule_engine import rule_engine
        rule_engine.start()
    except Exception as exc:  # noqa: BLE001
        logger.warning("RuleEngine 启动失败: %s", exc)

    # 6. 启动 WebSocket 消费协程
    consumer_task = asyncio.create_task(ws_manager.consume())

    logger.info("所有后台任务已启动")
    try:
        yield
    finally:
        logger.info("==== industrial_ai 边缘端关闭 ====")
        consumer_task.cancel()
        try:
            await consumer_task
        except asyncio.CancelledError:
            pass
        try:
            from modules.m0_rule_engine import rule_engine
            rule_engine.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            from modules.m3_health import health_bridge
            health_bridge.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            from modules.m5_control import cleanup as _cleanup_fan
            _cleanup_fan()
        except Exception:  # noqa: BLE001
            pass
        detection_bridge.stop()
        sensor_collector.stop()


# ---------------------------------------------------------------------------
# FastAPI 应用
# ---------------------------------------------------------------------------

app = FastAPI(
    title="industrial_ai-edge",
    description="边缘AI与大模型智能体的工业质检与预测性维护系统 - 边缘端",
    version="0.3.0",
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
# 边云协同：供云端 (cloud/) 调用的 REST API
# ---------------------------------------------------------------------------

@app.get("/api/sensor/latest")
async def sensor_latest() -> dict:
    """最新传感器读数（云端 Agent 工具 get_temperature 调用）。"""
    reading = sensor_collector.get_latest()
    if reading is None:
        return {"code": 1, "message": "暂无传感器数据", "data": None}
    from dataclasses import asdict, is_dataclass
    data = asdict(reading) if is_dataclass(reading) else dict(reading)
    return {"code": 0, "message": "ok", "data": data}


@app.get("/api/detection/latest")
async def detection_latest() -> dict:
    """最新一帧检测结果（云端 Agent 工具 detect_defect 调用）。"""
    result, _frame = detection_bridge.get_latest()
    if result is None:
        return {"code": 1, "message": "暂无检测结果", "data": None}
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "image_id": result.image_id,
            "timestamp": result.timestamp,
            "status": result.status,
            "max_confidence": result.max_confidence,
            "inference_ms": result.inference_ms,
            "model_backend": result.model_backend,
            "fail_count": len(result.fail_boxes),
            "low_conf_count": len(result.low_conf_boxes),
            "fail_boxes": [
                {"x1": b.x1, "y1": b.y1, "x2": b.x2, "y2": b.y2,
                 "confidence": round(b.confidence, 4), "cls_name": b.cls_name}
                for b in result.fail_boxes
            ],
            "low_conf_boxes": [
                {"x1": b.x1, "y1": b.y1, "x2": b.x2, "y2": b.y2,
                 "confidence": round(b.confidence, 4), "cls_name": b.cls_name}
                for b in result.low_conf_boxes
            ],
        },
    }


@app.get("/api/detection/summary")
async def detection_summary(window: str = "last_1h") -> dict:
    """时间窗口内缺陷统计（云端 Agent 工具 detect_defect 调用）。
    window: last_1h / last_24h / today"""
    from db import get_conn, _write_lock
    from datetime import datetime, timedelta, date

    now = datetime.now()
    if window == "last_1h":
        since = now - timedelta(hours=1)
        tables = [detection_table_name_safe(since.date()), detection_table_name_safe(now.date())]
    elif window == "last_24h":
        since = now - timedelta(hours=24)
        tables = [detection_table_name_safe((now - timedelta(days=d)).date()) for d in range(0, 2)]
    else:
        since = now - timedelta(hours=24)
        tables = [detection_table_name_safe(now.date())]

    tables = list(dict.fromkeys(tables))  # 去重保序
    counts = {"pass": 0, "fail": 0, "low_conf": 0}
    by_type: dict[str, int] = {}
    total = 0

    try:
        with get_conn() as conn:
            for tbl in tables:
                try:
                    rows = conn.execute(
                        f"SELECT type, status, COUNT(*) FROM {tbl} "
                        f"WHERE timestamp >= ? GROUP BY type, status",
                        (since.isoformat(),),
                    ).fetchall()
                    for t, st, c in rows:
                        total += c
                        if st in counts:
                            counts[st] += c
                        by_type[t] = by_type.get(t, 0) + c
                except Exception:  # noqa: BLE001
                    continue  # 表可能不存在
    except Exception as exc:  # noqa: BLE001
        logger.warning("detection_summary 查询失败: %s", exc)

    return {
        "code": 0,
        "message": "ok",
        "data": {
            "window": window,
            "since": since.isoformat(),
            "count": total,
            **counts,
            "by_type": by_type,
            "trend": "stable",
        },
    }


def detection_table_name_safe(d: date) -> str:
    from db import detection_table_name
    return detection_table_name(d)


@app.get("/api/health/latest")
async def health_latest() -> dict:
    """最新健康评分（云端 Agent 工具 evaluate_health 调用，Day3 实现）。"""
    try:
        from modules.m3_health import get_latest_health
        data = get_latest_health()
        if data is None:
            return {"code": 1, "message": "暂无健康评分", "data": None}
        return {"code": 0, "message": "ok", "data": data}
    except ImportError:
        return {"code": 1, "message": "M3 健康评分模块未实现 (Day3)", "data": None}
    except Exception as exc:  # noqa: BLE001
        return {"code": 1, "message": f"健康评分查询失败: {exc}", "data": None}


@app.post("/api/control/fan")
async def control_fan(body: dict) -> dict:
    """风扇控制（云端 Agent / 规则引擎调用，Day4 实现）。
    body: {"action": "on|off", "source": "agent|rule_engine|user"}
    约束 §4.3：幂等 + 回读 + 3 次重试
    """
    action = body.get("action", "off")
    source = body.get("source", "agent")
    try:
        from modules.m5_control import control_fan as _control
        result = _control(action, source=source)
        return {"code": 0, "message": "ok", "data": result}
    except ImportError:
        return {"code": 1, "message": "M5 控制模块未实现 (Day4)", "data": None}
    except Exception as exc:  # noqa: BLE001
        logger.exception("control_fan 异常")
        return {"code": 1, "message": f"控制失败: {exc}", "data": None}


@app.get("/api/control/fan/state")
async def fan_state() -> dict:
    """查询风扇当前状态（前端设备状态区用）。"""
    try:
        from modules.m5_control import get_fan_state
        return {"code": 0, "message": "ok", "data": get_fan_state()}
    except ImportError:
        return {"code": 1, "message": "M5 控制模块未实现 (Day4)", "data": None}
    except Exception as exc:  # noqa: BLE001
        return {"code": 1, "message": f"查询失败: {exc}", "data": None}


@app.get("/api/rule_engine/status")
async def rule_engine_status() -> dict:
    """规则引擎状态（约束 §4.2 安全回路可观测）。"""
    try:
        from modules.m0_rule_engine import rule_engine
        return {"code": 0, "message": "ok", "data": rule_engine.status()}
    except ImportError:
        return {"code": 1, "message": "规则引擎未实现 (Day4)", "data": None}
    except Exception as exc:  # noqa: BLE001
        return {"code": 1, "message": f"查询失败: {exc}", "data": None}


# ---------------------------------------------------------------------------
# Day6：历史查询 API（前端 History.vue 调用）
# 约束 §8.1：按天分表 sensor_data_YYYYMMDD / detection_records_YYYYMMDD
# 约束 §8.2：仅 fail 帧归档 7 天
# ---------------------------------------------------------------------------

def _parse_date(s: str) -> "date|None":
    """安全解析 YYYY-MM-DD。"""
    from datetime import datetime, date
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def _date_range(start: str, end: str):
    """返回 [start, end] 闭区间日期列表；非法时回退到今天。"""
    from datetime import date, timedelta
    sd = _parse_date(start)
    ed = _parse_date(end)
    today = date.today()
    if sd is None:
        sd = today
    if ed is None:
        ed = today
    if sd > ed:
        sd, ed = ed, sd
    # 限制最多 7 天，避免大表扫描
    if (ed - sd).days > 6:
        ed = sd + timedelta(days=6)
    days = []
    cur = sd
    while cur <= ed:
        days.append(cur)
        cur += timedelta(days=1)
    return days


@app.get("/api/detection/history")
async def detection_history(
    start: str = "",
    end: str = "",
    status: str = "",
    dtype: str = "",
    page: int = 1,
    page_size: int = 20,
) -> dict:
    """检测历史查询（Day6）。
    Query:
      start, end: YYYY-MM-DD，默认今天；最多跨度 7 天
      status: pass / fail / low_conf，空表示全部
      dtype: 缺陷类型（如 A6/F4），空表示全部
      page, page_size: 分页，默认 1/20，page_size 上限 100
    """
    from db import get_conn, detection_table_name

    if page < 1:
        page = 1
    if page_size < 1:
        page_size = 20
    if page_size > 100:
        page_size = 100

    days = _date_range(start, end)
    where_parts = []
    params: list = []
    if status:
        where_parts.append("status = ?")
        params.append(status)
    if dtype:
        where_parts.append("type = ?")
        params.append(dtype)
    where_sql = (" WHERE " + " AND ".join(where_parts)) if where_parts else ""

    items: list[dict] = []
    total = 0
    try:
        with get_conn() as conn:
            for d in days:
                tbl = detection_table_name(d)
                try:
                    # 计数
                    cnt = conn.execute(
                        f"SELECT COUNT(*) FROM {tbl}{where_sql}", params
                    ).fetchone()[0]
                    total += cnt
                    # 分页数据：用 OFFSET/LIMIT 简单实现（单表内）
                    rows = conn.execute(
                        f"SELECT id, timestamp, image_id, type, confidence, status, image_path "
                        f"FROM {tbl}{where_sql} ORDER BY timestamp DESC LIMIT ? OFFSET ?",
                        params + [page_size, 0],
                    ).fetchall()
                    for r in rows:
                        items.append({
                            "id": r[0],
                            "timestamp": r[1],
                            "image_id": r[2],
                            "type": r[3],
                            "confidence": round(r[4], 4) if r[4] is not None else None,
                            "status": r[5],
                            "image_path": r[6],
                            "date": d.isoformat(),
                        })
                except Exception:  # noqa: BLE001
                    continue  # 表可能不存在
    except Exception as exc:  # noqa: BLE001
        logger.warning("detection_history 查询失败: %s", exc)
        return {"code": 1, "message": f"查询失败: {exc}", "data": None}

    # 跨表合并后再按时间倒序、截断到 page_size
    items.sort(key=lambda x: x["timestamp"], reverse=True)
    items = items[:page_size]

    return {
        "code": 0,
        "message": "ok",
        "data": {
            "total": total,
            "page": page,
            "page_size": page_size,
            "items": items,
        },
    }


@app.get("/api/sensor/history")
async def sensor_history(
    start: str = "",
    end: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict:
    """传感器历史查询（Day6）。
    Query:
      start, end: YYYY-MM-DD，默认今天；最多跨度 7 天
      page, page_size: 分页，默认 1/50，page_size 上限 200
    返回字段：timestamp/env_t/humidity/light_level/cpu_t/cpu_usage/pm25/co2/tvoc/pressure/pir/flame
    """
    from db import get_conn, sensor_table_name

    if page < 1:
        page = 1
    if page_size < 1:
        page_size = 50
    if page_size > 200:
        page_size = 200

    days = _date_range(start, end)
    items: list[dict] = []
    total = 0
    try:
        with get_conn() as conn:
            for d in days:
                tbl = sensor_table_name(d)
                try:
                    cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                    total += cnt
                    rows = conn.execute(
                        f"SELECT timestamp, env_t, humidity, light_level, cpu_t, cpu_usage, "
                        f"pm25, co2, tvoc, pressure, pir, flame "
                        f"FROM {tbl} ORDER BY timestamp DESC LIMIT ? OFFSET ?",
                        (page_size, 0),
                    ).fetchall()
                    for r in rows:
                        items.append({
                            "timestamp": r[0],
                            "env_t": r[1],
                            "humidity": r[2],
                            "light_level": r[3],
                            "cpu_t": r[4],
                            "cpu_usage": r[5],
                            "pm25": r[6],
                            "co2": r[7],
                            "tvoc": r[8],
                            "pressure": r[9],
                            "pir": r[10],
                            "flame": r[11],
                            "date": d.isoformat(),
                        })
                except Exception:  # noqa: BLE001
                    continue
    except Exception as exc:  # noqa: BLE001
        logger.warning("sensor_history 查询失败: %s", exc)
        return {"code": 1, "message": f"查询失败: {exc}", "data": None}

    items.sort(key=lambda x: x["timestamp"], reverse=True)
    items = items[:page_size]

    return {
        "code": 0,
        "message": "ok",
        "data": {
            "total": total,
            "page": page,
            "page_size": page_size,
            "items": items,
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
