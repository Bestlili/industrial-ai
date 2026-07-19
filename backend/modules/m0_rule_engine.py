"""
M0 规则引擎 —— 安全回路兜底线程（边缘端）

对应 plan.md Day 4 任务：规则引擎兜底线程。
约束 §4.2：安全回路不得依赖 LLM 或网络，纯本地规则触发控制。
约束 §4.3：控制操作经 M5 control_fan（幂等 + 回读 + 重试）。

规则（约束 §4.2 + config.py 阈值）：
  R1: CPU 温度 > rule_fan_on_temp (50℃) 且 风扇 off → 开风扇
  R2: CPU 温度 < rule_fan_off_temp (40℃) 且 风扇 on → 关风扇
  R3: CPU 温度 > health_cpu_temp_alarm (80℃) → 广播 alarm
  R4: 连续 N 帧采集失败 → 广播 alarm（由 m1_capture 处理，此处仅监听）

规则引擎独立线程，每 rule_check_interval_s (5s) 检查一次，
不依赖任何 LLM/网络/Agent，断网仍可工作。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

from config import settings

logger = logging.getLogger(__name__)


class RuleEngine:
    """规则引擎兜底线程。"""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._last_cpu_t: float = 0.0
        self._alarm_cooldown: dict[str, float] = {}  # code -> last ts
        self._tick_count: int = 0

    # ---------------- 生命周期 ----------------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="rule-engine", daemon=True
        )
        self._thread.start()
        logger.info("RuleEngine 启动 (interval=%ds)", settings.rule_check_interval_s)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        logger.info("RuleEngine 已停止")

    # ---------------- 主循环 ----------------

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception as exc:  # noqa: BLE001
                logger.warning("RuleEngine tick 异常: %s", exc)
            self._stop.wait(settings.rule_check_interval_s)

    def _tick(self) -> None:
        """单次规则检查。"""
        self._tick_count += 1
        cpu_t = self._read_cpu_t()
        if cpu_t is None:
            return
        self._last_cpu_t = cpu_t

        # 获取当前风扇状态
        try:
            from modules.m5_control import get_fan_state, control_fan
        except ImportError:
            logger.debug("M5 未就绪，规则引擎跳过")
            return

        fan = get_fan_state()
        fan_state = fan.get("state", "off")

        # R1: 高温开风扇
        if cpu_t > settings.rule_fan_on_temp and fan_state == "off":
            logger.warning("R1 触发: cpu_t=%.1f℃ > %.1f, 开风扇", cpu_t, settings.rule_fan_on_temp)
            r = control_fan("on", source="rule_engine")
            if not r.get("ok"):
                self._emit_alarm("RULE_FAN_ON_FAILED", f"规则引擎开风扇失败: {r.get('error')}")

        # R2: 低温关风扇
        if cpu_t < settings.rule_fan_off_temp and fan_state == "on":
            logger.info("R2 触发: cpu_t=%.1f℃ < %.1f, 关风扇", cpu_t, settings.rule_fan_off_temp)
            r = control_fan("off", source="rule_engine")
            if not r.get("ok"):
                self._emit_alarm("RULE_FAN_OFF_FAILED", f"规则引擎关风扇失败: {r.get('error')}")

        # R3: 超温告警（80℃）
        if cpu_t > settings.health_cpu_temp_alarm:
            self._emit_alarm(
                "CPU_TEMP_HIGH",
                f"CPU 温度 {cpu_t:.1f}℃ 超过告警阈值 {settings.health_cpu_temp_alarm}℃",
                cooldown_s=30,
            )

    # ---------------- 辅助 ----------------

    def _read_cpu_t(self) -> Optional[float]:
        """读取 CPU 温度。优先用 M2 最新读数，回退到 sysfs。"""
        # 1. 从 M2 传感器读最新值
        try:
            from websocket.ws_manager import sensor_collector
            reading = sensor_collector.get_latest()
            if reading and reading.cpu_t is not None:
                return float(reading.cpu_t)
        except Exception:  # noqa: BLE001
            pass

        # 2. sysfs（Jetson 通用）
        try:
            with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
                return int(f.read().strip()) / 1000.0
        except Exception:  # noqa: BLE001
            pass

        # 3. psutil 回退（非 CPU 温度，但能反映设备负载，仅作占位）
        try:
            import psutil
            # sensors_temperatures 在 Jetson 上通常可用
            temps = psutil.sensors_temperatures()
            for name, entries in temps.items():
                if entries:
                    return float(entries[0].current)
        except Exception:  # noqa: BLE001
            pass

        return None

    def _emit_alarm(self, code: str, message: str, cooldown_s: float = 60) -> None:
        """广播告警（带冷却，避免刷屏）。"""
        now = time.time()
        last = self._alarm_cooldown.get(code, 0.0)
        if now - last < cooldown_s:
            return
        self._alarm_cooldown[code] = now
        logger.warning("ALARM %s: %s", code, message)
        try:
            from websocket.ws_manager import ws_manager
            ws_manager.broadcast_alarm({
                "code": code,
                "message": message,
                "source": "rule_engine",
                "timestamp": now,
            })
        except Exception as exc:  # noqa: BLE001
            logger.debug("告警广播失败: %s", exc)

    def status(self) -> dict:
        return {
            "running": bool(self._thread and self._thread.is_alive()),
            "tick_count": self._tick_count,
            "last_cpu_t": self._last_cpu_t,
            "rules": {
                "fan_on_temp": settings.rule_fan_on_temp,
                "fan_off_temp": settings.rule_fan_off_temp,
                "cpu_temp_alarm": settings.health_cpu_temp_alarm,
            },
        }


# 单例
rule_engine = RuleEngine()
_bridge_lock = threading.Lock()


def start_rule_engine() -> None:
    with _bridge_lock:
        rule_engine.start()


def stop_rule_engine() -> None:
    with _bridge_lock:
        rule_engine.stop()


if __name__ == "__main__":
    # 自检：mock 模式下跑 2 个 tick
    settings.control_mock = True
    settings.sensor_mock = True
    rule_engine.start()
    time.sleep(7)
    print("status:", rule_engine.status())
    rule_engine.stop()
