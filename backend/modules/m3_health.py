"""
M3 健康评估 —— 设备健康评分模块 (边云协同架构 B - 边缘端)

对应 plan.md Day 3 任务 1、2：
  - 健康评分计算（分段公式）→ 后端 m3_health.py
  - 风险分级 + WebSocket health 推送（health 事件可推送）

规范 §3.3 健康评分分段公式：
  score = 100 - temp_penalty - runtime_penalty - defect_penalty
    temp_penalty:    cpu_t <45→0; 45-70 线性 0-30; >70→30 + (cpu_t-70)*1.5
    runtime_penalty: 运行时长 <7d→0; >7d 线性 0-15 (上限 15)
    defect_penalty:  近 1h fail 帧数 × 2 (上限 25)

风险分级：
  score ≥ 85 → normal
  60 ≤ score < 85 → attention
  score < 60 → risk

约束 §9：health 事件 60s 推送
约束 §3.2：M3 不得反向调用 M4；可被 M4 (云端) 通过 edge_client 调用
约束 §1.1 B6：cpu_t >80℃ 告警
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from typing import Optional

from config import settings
from db import get_conn, _write_lock, detection_table_name, sensor_table_name
from datetime import date

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 健康评分数据结构（对应 db.py health_scores 表）
# ---------------------------------------------------------------------------

@dataclass
class HealthScore:
    """单次健康评分结果。"""
    timestamp: str
    score: int               # 0-100
    level: str               # 'normal' | 'attention' | 'risk'
    temp_penalty: int
    runtime_penalty: int
    defect_penalty: int
    trend: str = "stable"    # 'up' | 'down' | 'stable'
    cpu_t: Optional[float] = None
    fail_count_1h: int = 0
    runtime_hours: float = 0.0


# ---------------------------------------------------------------------------
# 分段惩罚函数（规范 §3.3）
# ---------------------------------------------------------------------------

def _temp_penalty(cpu_t: Optional[float]) -> int:
    """温度惩罚。
    cpu_t <45 → 0
    45-70    → 线性 0-30
    >70      → 30 + (cpu_t-70)*1.5 (上限 50)
    """
    if cpu_t is None:
        return 0
    if cpu_t < settings.health_temp_threshold:  # 默认 45
        return 0
    if cpu_t <= 70.0:
        # 45→0, 70→30 线性
        ratio = (cpu_t - settings.health_temp_threshold) / (70.0 - settings.health_temp_threshold)
        return int(ratio * 30)
    # >70
    return min(50, int(30 + (cpu_t - 70.0) * 1.5))


def _runtime_penalty(runtime_hours: float) -> int:
    """运行时长惩罚。
    <7d (168h) → 0
    >7d        → 线性 0-15 (168h→0, 336h→15)，上限 15
    """
    if runtime_hours < 168.0:
        return 0
    # 7d 后每 7d 扣 15/2=7.5；336h(14d) 扣满 15
    over = runtime_hours - 168.0
    return min(15, int(over / 168.0 * 15))


def _defect_penalty(fail_count_1h: int) -> int:
    """缺陷惩罚。近 1h fail 帧数 × 2，上限 25。"""
    return min(25, fail_count_1h * 2)


def _level(score: int) -> str:
    if score >= 85:
        return "normal"
    if score >= 60:
        return "attention"
    return "risk"


# ---------------------------------------------------------------------------
# 数据采集辅助
# ---------------------------------------------------------------------------

def _get_latest_cpu_t() -> Optional[float]:
    """从 sensor_data 当日表读最新 cpu_t。"""
    try:
        tbl = sensor_table_name(date.today())
        with get_conn() as conn:
            row = conn.execute(
                f"SELECT cpu_t FROM {tbl} WHERE cpu_t IS NOT NULL "
                f"ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return float(row["cpu_t"]) if row else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("读取最新 cpu_t 失败: %s", exc)
        return None


def _count_fail_last_1h() -> int:
    """统计近 1h 的 fail 帧数（跨日表）。"""
    try:
        now = datetime.now()
        since = now - timedelta(hours=1)
        # 可能跨 2 张日表
        tables = list(dict.fromkeys([
            detection_table_name(since.date()),
            detection_table_name(now.date()),
        ]))
        total = 0
        with get_conn() as conn:
            for tbl in tables:
                try:
                    row = conn.execute(
                        f"SELECT COUNT(*) AS c FROM {tbl} "
                        f"WHERE timestamp >= ? AND status='fail'",
                        (since.isoformat(),),
                    ).fetchone()
                    total += int(row["c"]) if row else 0
                except Exception:  # noqa: BLE001
                    continue
        return total
    except Exception as exc:  # noqa: BLE001
        logger.debug("统计近 1h fail 失败: %s", exc)
        return 0


def _get_runtime_hours() -> float:
    """获取系统运行时长（小时）。优先用 psutil 的 boot_time。"""
    try:
        import psutil
        boot = psutil.boot_time()
        return (time.time() - boot) / 3600.0
    except Exception:  # noqa: BLE001
        return 0.0


# ---------------------------------------------------------------------------
# 健康评分计算
# ---------------------------------------------------------------------------

def compute_health(
    cpu_t: Optional[float] = None,
    fail_count_1h: Optional[int] = None,
    runtime_hours: Optional[float] = None,
) -> HealthScore:
    """
    计算单次健康评分。参数为 None 时自动从 DB/psutil 采集。

    Returns:
        HealthScore
    """
    if cpu_t is None:
        cpu_t = _get_latest_cpu_t()
    if fail_count_1h is None:
        fail_count_1h = _count_fail_last_1h()
    if runtime_hours is None:
        runtime_hours = _get_runtime_hours()

    tp = _temp_penalty(cpu_t)
    rp = _runtime_penalty(runtime_hours)
    dp = _defect_penalty(fail_count_1h)

    score = max(0, min(100, 100 - tp - rp - dp))
    level = _level(score)

    return HealthScore(
        timestamp=datetime.now().isoformat(),
        score=score,
        level=level,
        temp_penalty=tp,
        runtime_penalty=rp,
        defect_penalty=dp,
        trend="stable",  # 趋势由 HealthBridge 对比上一次评分填充
        cpu_t=cpu_t,
        fail_count_1h=fail_count_1h,
        runtime_hours=runtime_hours,
    )


# ---------------------------------------------------------------------------
# 写入 health_scores 表
# ---------------------------------------------------------------------------

def _save_health(hs: HealthScore) -> None:
    try:
        with get_conn() as conn, _write_lock:
            conn.execute(
                """INSERT INTO health_scores
                (timestamp, score, level, temp_penalty, runtime_penalty, defect_penalty, trend)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (hs.timestamp, hs.score, hs.level,
                 hs.temp_penalty, hs.runtime_penalty, hs.defect_penalty, hs.trend),
            )
    except Exception:  # noqa: BLE001
        logger.exception("health_scores 写入失败")


def _latest_from_db() -> Optional[dict]:
    """从 DB 读最新一条 health_scores 记录（供 REST API）。"""
    try:
        with get_conn() as conn:
            row = conn.execute(
                """SELECT timestamp, score, level, temp_penalty,
                          runtime_penalty, defect_penalty, trend
                   FROM health_scores ORDER BY id DESC LIMIT 1"""
            ).fetchone()
            if not row:
                return None
            return dict(row)
    except Exception:  # noqa: BLE001
        return None


def get_latest_health() -> Optional[dict]:
    """对外接口：返回最新健康评分（REST API /api/health/latest 调用）。"""
    # 优先用内存缓存
    with _bridge_lock:
        if _latest_health_cache is not None:
            d = asdict(_latest_health_cache)
            # 只返回 DB schema 字段 + 关键上下文
            return {
                "timestamp": d["timestamp"],
                "score": d["score"],
                "level": d["level"],
                "temp_penalty": d["temp_penalty"],
                "runtime_penalty": d["runtime_penalty"],
                "defect_penalty": d["defect_penalty"],
                "trend": d["trend"],
                "cpu_t": d.get("cpu_t"),
                "fail_count_1h": d.get("fail_count_1h", 0),
                "runtime_hours": d.get("runtime_hours", 0.0),
            }
    return _latest_from_db()


# ---------------------------------------------------------------------------
# HealthBridge —— 后台线程，60s 算一次 + WS 推送
# ---------------------------------------------------------------------------

_bridge_lock = threading.Lock()
_latest_health_cache: Optional[HealthScore] = None
_prev_score: Optional[int] = None


class HealthBridge:
    """
    后台线程：周期性计算健康评分 → 写 DB → 推送 WebSocket health 事件。

    约束 §9：health 事件 60s 推送
    约束 §4.2：本模块不依赖 LLM/网络，纯本地计算
    """

    def __init__(self, interval_s: Optional[int] = None) -> None:
        self.interval_s = settings.health_interval_s if interval_s is None else int(interval_s)
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    def start(self) -> bool:
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name="health-bridge",
            daemon=True,
        )
        self._thread.start()
        logger.info("HealthBridge 已启动 interval=%ds", self.interval_s)
        return True

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        # 首次立即算一次
        self._tick()
        while not self._stop_event.is_set():
            if self._stop_event.wait(self.interval_s):
                break
            self._tick()

    def _tick(self) -> None:
        try:
            hs = compute_health()

            # 趋势：对比上一次评分
            global _prev_score
            with _bridge_lock:
                if _prev_score is not None:
                    if hs.score > _prev_score + 2:
                        hs.trend = "up"
                    elif hs.score < _prev_score - 2:
                        hs.trend = "down"
                    else:
                        hs.trend = "stable"
                _prev_score = hs.score
                global _latest_health_cache
                _latest_health_cache = hs

            # 写 DB
            _save_health(hs)

            # WS 推送
            try:
                from websocket.ws_manager import ws_manager
                ws_manager.broadcast_health({
                    "timestamp": hs.timestamp,
                    "score": hs.score,
                    "level": hs.level,
                    "temp_penalty": hs.temp_penalty,
                    "runtime_penalty": hs.runtime_penalty,
                    "defect_penalty": hs.defect_penalty,
                    "trend": hs.trend,
                    "cpu_t": hs.cpu_t,
                    "fail_count_1h": hs.fail_count_1h,
                })
            except Exception as exc:  # noqa: BLE001
                logger.debug("health WS 推送失败: %s", exc)

            # cpu_t >80 报警（约束 §1.1 B6）
            if hs.cpu_t is not None and hs.cpu_t > settings.health_cpu_temp_alarm:
                try:
                    from websocket.ws_manager import ws_manager
                    ws_manager.broadcast_alarm({
                        "timestamp": hs.timestamp,
                        "code": "CPU_TEMP_ALARM",
                        "message": f"CPU 温度 {hs.cpu_t:.1f}℃ 超过告警阈值 {settings.health_cpu_temp_alarm}℃",
                        "level": "high",
                    })
                except Exception:  # noqa: BLE001
                    pass

            logger.info("健康评分: score=%d level=%s cpu_t=%s fail_1h=%d",
                        hs.score, hs.level, hs.cpu_t, hs.fail_count_1h)
        except Exception as exc:  # noqa: BLE001
            logger.exception("HealthBridge tick 异常: %s", exc)


# ---------------------------------------------------------------------------
# 单例
# ---------------------------------------------------------------------------

health_bridge = HealthBridge()


# ---------------------------------------------------------------------------
# CLI 自测
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="M3 健康评分自测")
    parser.add_argument("--mock-sensor", action="store_true", help="用 mock 传感器读数")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    # 不依赖传感器线程，直接用 mock 值算
    cpu_t = 55.0 if args.mock_sensor else None
    hs = compute_health(cpu_t=cpu_t, fail_count_1h=3, runtime_hours=200.0)
    print(f"score={hs.score} level={hs.level}")
    print(f"  temp_penalty={hs.temp_penalty} (cpu_t={hs.cpu_t})")
    print(f"  runtime_penalty={hs.runtime_penalty} (hours={hs.runtime_hours})")
    print(f"  defect_penalty={hs.defect_penalty} (fail_1h={hs.fail_count_1h})")
    print(f"  trend={hs.trend}")
