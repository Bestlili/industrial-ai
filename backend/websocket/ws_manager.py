"""
M6 Web —— WebSocket 推送管理模块

对应 plan.md Day 2 任务 7：
  - WebSocket 推送 detection / sensor 事件
  - 后端 10fps 推送 detection，前端 2fps 节流（约束 §9）

约束 §3.2：M6 可调用 M0 / M4；不得反向被业务模块调用
约束 §9：事件类型固定为 detection / sensor / health / agent_reply / alarm
约束 §4.4：采集/推理异常不得阻塞 WebSocket 线程
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import threading
import time
from dataclasses import asdict, is_dataclass
from datetime import datetime
from typing import Any, Optional

from config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 事件类型常量（约束 §9）
# ---------------------------------------------------------------------------

EVENT_DETECTION = "detection"
EVENT_SENSOR = "sensor"
EVENT_HEALTH = "health"
EVENT_AGENT_REPLY = "agent_reply"
EVENT_ALARM = "alarm"


# ---------------------------------------------------------------------------
# 连接管理器（线程安全）
# ---------------------------------------------------------------------------

class WebSocketManager:
    """
    WebSocket 连接管理器 + 事件广播。

    设计：
      - 业务线程（采集/推理/传感器）调用 broadcast_* 同步方法推送事件
      - 内部维护一个 asyncio.Queue 跨线程传递事件
      - FastAPI 的 WS 端点通过 asyncconsume() 消费队列并广播到所有连接
      - 单个连接异常不影响其他连接（约束 §4.4）

    节流策略（约束 §9）：
      - detection: 后端 10fps 推送，前端各自 2fps 节流（在前端 useWebSocket 实现）
      - sensor: 1s 一次，直接渲染
      - health: 60s 一次，直接渲染
    """

    def __init__(self, max_queue_size: int = 256) -> None:
        self._connections: set[Any] = set()  # starlette.websockets.WebSocket 实例
        self._conn_lock = threading.Lock()
        self._queue: Optional[asyncio.Queue] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._max_queue_size = max_queue_size
        self._stats = {
            "detection_sent": 0,
            "sensor_sent": 0,
            "health_sent": 0,
            "agent_reply_sent": 0,
            "alarm_sent": 0,
            "dropped": 0,
            "connections_total": 0,
        }

    # ---------------- 生命周期 ----------------

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """由 FastAPI startup 事件调用，绑定主事件循环并创建队列。"""
        self._loop = loop
        self._queue = asyncio.Queue(maxsize=self._max_queue_size)

    def add_connection(self, ws: Any) -> None:
        with self._conn_lock:
            self._connections.add(ws)
            self._stats["connections_total"] += 1
        logger.info("WebSocket 连接已加入，当前连接数: %d", len(self._connections))

    def remove_connection(self, ws: Any) -> None:
        with self._conn_lock:
            self._connections.discard(ws)
        logger.info("WebSocket 连接已移除，当前连接数: %d", len(self._connections))

    def connection_count(self) -> int:
        with self._conn_lock:
            return len(self._connections)

    # ---------------- 业务线程调用入口（同步） ----------------

    def _enqueue_from_thread(self, event: dict) -> None:
        """从非 asyncio 线程安全投递事件到队列。"""
        if self._loop is None or self._queue is None:
            logger.debug("WebSocket 未就绪，丢弃事件: %s", event.get("type"))
            self._stats["dropped"] += 1
            return
        try:
            self._loop.call_soon_threadsafe(self._safe_put_nowait, event)
        except RuntimeError:
            # loop 已关闭
            self._stats["dropped"] += 1

    def _safe_put_nowait(self, event: dict) -> None:
        if self._queue is None:
            return
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            # 丢弃最旧的事件，保留最新（避免阻塞业务线程）
            try:
                self._queue.get_nowait()
                self._queue.put_nowait(event)
                self._stats["dropped"] += 1
            except asyncio.QueueEmpty:
                pass

    # ---------------- 事件构造 + 投递 ----------------

    def broadcast_detection(self, result, frame_jpeg_b64: Optional[str] = None) -> None:
        """
        推理结果推送（10fps，约束 §9）。

        Args:
            result: InferenceResult（m1_inference.py）
            frame_jpeg_b64: 可选的 JPEG base64 编码帧（前端预览）
        """
        event = {
            "type": EVENT_DETECTION,
            "timestamp": result.timestamp,
            "data": {
                "image_id": result.image_id,
                "status": result.status,
                "max_confidence": result.max_confidence,
                "inference_ms": result.inference_ms,
                "model_backend": result.model_backend,
                "fail_boxes": [_box_dict(b) for b in result.fail_boxes],
                "low_conf_boxes": [_box_dict(b) for b in result.low_conf_boxes],
                "frame": frame_jpeg_b64,  # 可能为 None
            },
        }
        self._enqueue_from_thread(event)
        self._stats["detection_sent"] += 1

    def broadcast_sensor(self, reading) -> None:
        """传感器读数推送（1s，约束 §9）。"""
        data = asdict(reading) if is_dataclass(reading) else dict(reading)
        event = {
            "type": EVENT_SENSOR,
            "timestamp": data.get("timestamp", datetime.now().isoformat()),
            "data": data,
        }
        self._enqueue_from_thread(event)
        self._stats["sensor_sent"] += 1

    def broadcast_health(self, health_data: dict) -> None:
        """健康评分推送（60s，约束 §9）。Day 3 实现。"""
        event = {
            "type": EVENT_HEALTH,
            "timestamp": health_data.get("timestamp", datetime.now().isoformat()),
            "data": health_data,
        }
        self._enqueue_from_thread(event)
        self._stats["health_sent"] += 1

    def broadcast_agent_reply(self, reply: dict) -> None:
        """Agent 回复推送（触发时）。Day 3 实现。"""
        event = {
            "type": EVENT_AGENT_REPLY,
            "timestamp": reply.get("timestamp", datetime.now().isoformat()),
            "data": reply,
        }
        self._enqueue_from_thread(event)
        self._stats["agent_reply_sent"] += 1

    def broadcast_alarm(self, alarm: dict) -> None:
        """报警推送（触发时）。"""
        event = {
            "type": EVENT_ALARM,
            "timestamp": alarm.get("timestamp", datetime.now().isoformat()),
            "data": alarm,
        }
        self._enqueue_from_thread(event)
        self._stats["alarm_sent"] += 1

    # ---------------- FastAPI WS 端点消费 ----------------

    async def consume(self) -> None:
        """
        FastAPI 后台任务：从队列消费事件并广播到所有连接。
        单连接异常不影响其他连接（约束 §4.4）。
        """
        if self._queue is None:
            logger.warning("consume() 被调用但队列未初始化")
            return

        while True:
            event = await self._queue.get()
            with self._conn_lock:
                conns = list(self._connections)
            if not conns:
                continue

            payload = json.dumps(event, ensure_ascii=False, default=str)
            dead: list[Any] = []
            for ws in conns:
                try:
                    await ws.send_text(payload)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("连接发送失败，标记移除: %s", exc)
                    dead.append(ws)
            if dead:
                with self._conn_lock:
                    for ws in dead:
                        self._connections.discard(ws)

    # ---------------- 状态 ----------------

    def stats(self) -> dict:
        with self._conn_lock:
            conn_count = len(self._connections)
        return {
            "connections_current": conn_count,
            **self._stats,
        }


def _box_dict(b) -> dict:
    return {
        "x1": b.x1, "y1": b.y1, "x2": b.x2, "y2": b.y2,
        "confidence": round(b.confidence, 4),
        "cls_id": b.cls_id, "cls_name": b.cls_name,
    }


# ---------------------------------------------------------------------------
# 帧编码工具（JPEG → base64）
# ---------------------------------------------------------------------------

def encode_frame_jpeg_b64(frame, quality: Optional[int] = None) -> str:
    """
    将 OpenCV BGR 帧编码为 JPEG base64 字符串，供 WebSocket 传输。
    quality 默认 70（前端预览用，不必归档质量）。
    """
    import cv2  # 延迟导入，避免非视觉线程依赖
    q = settings.image_quality if quality is None else int(quality)
    # 前端预览用较低质量，降低带宽
    preview_q = min(q, 70)
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), preview_q])
    if not ok:
        return ""
    return base64.b64encode(buf.tobytes()).decode("ascii")


# ---------------------------------------------------------------------------
# 单例
# ---------------------------------------------------------------------------

ws_manager = WebSocketManager()


# ---------------------------------------------------------------------------
# 推理 → WebSocket 桥接线程
# ---------------------------------------------------------------------------

class DetectionBridge:
    """
    桥接线程：从采集器读帧 → 质量校验 → 推理 → 写库 → 推送 WebSocket。

    约束 §9：detection 后端 10fps 推送
    约束 §8.2：仅 fail 帧归档
    约束 §4.4：采集/推理异常不得阻塞流水线
    """

    def __init__(self, target_fps: Optional[int] = None) -> None:
        self.target_fps = settings.ws_detection_fps if target_fps is None else int(target_fps)
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._latest_result = None
        self._latest_frame = None
        self._lock = threading.Lock()

    def start(self) -> bool:
        from modules.m1_capture import capture_manager
        from modules.m1_inference import inference_engine, archive_fail_image

        if not capture_manager.start():
            logger.error("采集器启动失败，DetectionBridge 不启动")
            return False
        if not inference_engine.load():
            logger.warning("模型未加载，使用 mock 后端继续")

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name="detection-bridge",
            daemon=True,
        )
        self._thread.start()
        logger.info("DetectionBridge 已启动 target_fps=%d", self.target_fps)
        return True

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        from modules.m1_capture import capture_manager
        capture_manager.stop()

    def _loop(self) -> None:
        from modules.m1_capture import capture_manager
        from modules.m1_inference import inference_engine, archive_fail_image
        from modules.m1_quality_check import read_with_quality_check
        from db import ensure_today_tables, get_conn, _write_lock
        from db import detection_table_name
        from datetime import date

        interval = 1.0 / self.target_fps

        while not self._stop_event.is_set():
            loop_start = time.monotonic()

            try:
                frame, qr = read_with_quality_check(capture_manager)
                if frame is None or not qr.ok:
                    # 推送一个空 detection 事件，让前端知道还在跑
                    if not capture_manager.get_status().available:
                        ws_manager.broadcast_alarm({
                            "timestamp": datetime.now().isoformat(),
                            "code": "CAPTURE_UNAVAILABLE",
                            "message": "视觉源异常：连续 30 帧失败",
                        })
                    self._stop_event.wait(interval)
                    continue

                result = inference_engine.infer_with_filter(frame)

                # 缓存最新（供 REST API 拉取当前帧）
                with self._lock:
                    self._latest_result = result
                    self._latest_frame = frame

                # 仅 fail 归档（约束 §8.2）
                archive_path = archive_fail_image(frame, result) if result.status == "fail" else None

                # 写入 detection_records_YYYYMMDD 分表
                try:
                    ensure_today_tables()
                    tbl = detection_table_name(date.today())
                    boxes_to_record = result.fail_boxes + result.low_conf_boxes
                    with get_conn() as conn, _write_lock:
                        for b in boxes_to_record:
                            status = "fail" if b.confidence >= settings.conf_high else "low_conf"
                            conn.execute(
                                f"""INSERT INTO {tbl}
                                (timestamp, image_id, type, confidence, status, image_path)
                                VALUES (?, ?, ?, ?, ?, ?)""",
                                (result.timestamp, result.image_id, b.cls_name,
                                 b.confidence, status, archive_path),
                            )
                except Exception:  # noqa: BLE001
                    logger.exception("detection_records 写入失败")

                # 推送 WebSocket（带 JPEG base64 预览帧）
                preview_b64 = encode_frame_jpeg_b64(
                    inference_engine.draw_boxes(frame, result)
                )
                ws_manager.broadcast_detection(result, preview_b64)

            except Exception as exc:  # noqa: BLE001
                logger.exception("DetectionBridge 循环异常: %s", exc)
                self._stop_event.wait(interval)
                continue

            # 帧率控制
            spent = time.monotonic() - loop_start
            remaining = interval - spent
            if remaining > 0:
                self._stop_event.wait(remaining)

    def get_latest(self) -> tuple[Optional[Any], Optional[Any]]:
        """返回 (latest_result, latest_frame) 供 REST API。"""
        with self._lock:
            return self._latest_result, self._latest_frame


# ---------------------------------------------------------------------------
# 单例
# ---------------------------------------------------------------------------

detection_bridge = DetectionBridge()


# ---------------------------------------------------------------------------
# CLI 自测（无 FastAPI，仅打印事件）
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="WebSocket 推送管理自测")
    parser.add_argument("--seconds", type=int, default=10)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    # 模拟一个 asyncio loop
    loop = asyncio.new_event_loop()
    ws_manager.attach_loop(loop)

    # 模拟业务线程推送
    def fake_producer() -> None:
        from modules.m2_sensor_collector import sensor_collector
        sensor_collector.add_listener(lambda r: ws_manager.broadcast_sensor(r))
        sensor_collector.start()
        time.sleep(args.seconds)
        sensor_collector.stop()

    t = threading.Thread(target=fake_producer, daemon=True)
    t.start()

    # 消费打印
    async def run() -> None:
        consumer_task = asyncio.create_task(_print_consumer())
        await asyncio.sleep(args.seconds)
        consumer_task.cancel()

    async def _print_consumer() -> None:
        if ws_manager._queue is None:
            return
        while True:
            event = await ws_manager._queue.get()
            t = event.get("type")
            ts = event.get("timestamp", "")[:19]
            if t == EVENT_SENSOR:
                d = event["data"]
                print(f"[{ts}] sensor env_t={d.get('env_t')} cpu_t={d.get('cpu_t')}")
            else:
                print(f"[{ts}] {t}")

    loop.run_until_complete(run())
    print("\n==== ws_manager stats ====")
    for k, v in ws_manager.stats().items():
        print(f"  {k}: {v}")
