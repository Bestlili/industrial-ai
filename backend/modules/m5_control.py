"""
M5 自动控制 —— 风扇控制模块（边缘端）

对应 plan.md Day 4 任务：GPIO 控制 + 幂等 + 回读 + 3 次重试。
约束 §4.3：控制操作幂等 + 回读校验 + 3 次重试，失败回退到上一稳定态。
约束 §4.2：安全回路不得依赖 LLM 或网络，本模块只接受本地 HTTP 调用。
约束 §3.2：M5 不得反向调用 M4；可被 M4 (经 HTTP) / M0 规则引擎调用。

Jetson Orin Nano 上风扇控制可用：
  1. GPIO 引脚（BOARD 18）驱动继电器 — 需 RPi.GPIO/Jetson.GPIO
  2. nvfancontrol / sysfs pwm 风扇接口
  3. mock 模式（开发/演示用）

非 Jetson 环境或 control_mock=True 时使用 mock，仅记录状态。
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, asdict
from typing import Optional

from config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 状态记录（幂等性依据）
# ---------------------------------------------------------------------------

@dataclass
class FanState:
    """风扇当前状态（内存中维护，作为幂等判断与回读基准）。"""
    state: str = "off"          # "on" / "off"
    source: str = "init"        # user / agent / rule_engine / init
    updated_at: float = 0.0     # unix ts
    retries: int = 0            # 最近一次操作的重试次数
    last_error: str = ""


_state_lock = threading.Lock()
_current_state = FanState(state="off", source="init", updated_at=time.time())
_gpio_initialized = False
_gpio_available = False


# ---------------------------------------------------------------------------
# GPIO 初始化（Jetson.GPIO / RPi.GPIO，失败自动降级到 mock）
# ---------------------------------------------------------------------------

def _init_gpio() -> bool:
    """初始化 GPIO 引脚。返回是否真实 GPIO 可用。"""
    global _gpio_initialized, _gpio_available
    if _gpio_initialized:
        return _gpio_available
    _gpio_initialized = True

    if settings.control_mock:
        logger.info("M5 控制使用 mock 模式 (control_mock=True)")
        _gpio_available = False
        return False

    pin = settings.fan_gpio_pin
    # 优先 Jetson.GPIO
    try:
        import Jetson.GPIO as GPIO  # type: ignore
        GPIO.setmode(GPIO.BOARD)
        GPIO.setup(pin, GPIO.OUT, initial=GPIO.LOW)
        _gpio_available = True
        logger.info("M5 GPIO 初始化成功 (Jetson.GPIO, BOARD pin=%d)", pin)
        return True
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("Jetson.GPIO 初始化失败: %s", exc)

    # 备选 RPi.GPIO
    try:
        import RPi.GPIO as GPIO  # type: ignore
        GPIO.setmode(GPIO.BOARD)
        GPIO.setup(pin, GPIO.OUT, initial=GPIO.LOW)
        _gpio_available = True
        logger.info("M5 GPIO 初始化成功 (RPi.GPIO, BOARD pin=%d)", pin)
        return True
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("RPi.GPIO 初始化失败: %s", exc)

    logger.warning("M5 GPIO 不可用，回退到 mock 模式")
    _gpio_available = False
    return False


def _write_gpio(state: str) -> bool:
    """底层写 GPIO。返回是否成功。"""
    if not _gpio_available:
        # mock：模拟偶发失败（5% 概率），用于验证重试逻辑
        import random
        if random.random() < 0.05:
            return False
        return True
    try:
        import Jetson.GPIO as GPIO  # type: ignore
        pin = settings.fan_gpio_pin
        GPIO.output(pin, GPIO.HIGH if state == "on" else GPIO.LOW)
        return True
    except Exception:  # noqa: BLE001
        try:
            import RPi.GPIO as GPIO  # type: ignore
            pin = settings.fan_gpio_pin
            GPIO.output(pin, GPIO.HIGH if state == "on" else GPIO.LOW)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("GPIO 写入失败: %s", exc)
            return False


def _read_gpio() -> Optional[str]:
    """回读 GPIO 当前电平，返回 "on"/"off"/None。"""
    if not _gpio_available:
        return _current_state.state  # mock：返回内存状态
    try:
        import Jetson.GPIO as GPIO  # type: ignore
        pin = settings.fan_gpio_pin
        return "on" if GPIO.input(pin) == GPIO.HIGH else "off"
    except Exception:  # noqa: BLE001
        try:
            import RPi.GPIO as GPIO  # type: ignore
            pin = settings.fan_gpio_pin
            return "on" if GPIO.input(pin) == GPIO.HIGH else "off"
        except Exception as exc:  # noqa: BLE001
            logger.warning("GPIO 回读失败: %s", exc)
            return None


# ---------------------------------------------------------------------------
# 对外接口：control_fan（幂等 + 回读 + 3 次重试）
# ---------------------------------------------------------------------------

def control_fan(action: str, source: str = "agent") -> dict:
    """
    控制风扇开关。约束 §4.3：幂等 + 回读 + 3 次重试。

    action: "on" / "off"
    source: "user" / "agent" / "rule_engine"
    返回: {ok, actual_state, source, retries, error}
    """
    if action not in ("on", "off"):
        return {"ok": False, "actual_state": _current_state.state,
                "source": source, "retries": 0, "error": "invalid_action"}

    _init_gpio()

    with _state_lock:
        # 幂等：目标态与当前态一致则直接返回成功
        if _current_state.state == action:
            logger.info("M5 幂等命中: state=%s source=%s", action, source)
            # 更新 source 记录（便于审计谁触发）
            _current_state.source = source
            _current_state.updated_at = time.time()
            return {"ok": True, "actual_state": action, "source": source,
                    "retries": 0, "error": ""}

        # 重试循环
        retries = 0
        last_err = ""
        for attempt in range(settings.control_retry_count):
            retries = attempt + 1
            ok = _write_gpio(action)
            if not ok:
                last_err = "gpio_write_failed"
                time.sleep(settings.control_retry_delay_ms / 1000.0)
                continue
            # 回读校验
            time.sleep(0.02)  # 20ms 让电平稳定
            readback = _read_gpio()
            if readback == action:
                _current_state.state = action
                _current_state.source = source
                _current_state.updated_at = time.time()
                _current_state.retries = retries
                _current_state.last_error = ""
                logger.info("M5 控制成功: %s source=%s retries=%d", action, source, retries)
                _broadcast_fan_state()
                return {"ok": True, "actual_state": action, "source": source,
                        "retries": retries, "error": ""}
            last_err = f"readback_mismatch: expected={action} got={readback}"
            logger.warning("M5 回读不匹配: %s", last_err)
            time.sleep(settings.control_retry_delay_ms / 1000.0)

        # 重试全部失败：保持上一稳定态，记录错误
        _current_state.retries = retries
        _current_state.last_error = last_err
        logger.error("M5 控制失败: action=%s source=%s err=%s", action, source, last_err)
        _broadcast_fan_state(alarm=True)
        return {"ok": False, "actual_state": _current_state.state,
                "source": source, "retries": retries, "error": last_err}


def get_fan_state() -> dict:
    """查询当前风扇状态（供前端/Agent 读）。"""
    with _state_lock:
        return asdict(_current_state)


# ---------------------------------------------------------------------------
# WS 广播（约束 §9: control 事件，复用 ws_manager）
# ---------------------------------------------------------------------------

def _broadcast_fan_state(alarm: bool = False) -> None:
    """风扇状态变化时广播到前端。

    约束 §9: 事件类型固定为 detection/sensor/health/agent_reply/alarm，
    control 不在其中。因此：
      - 控制失败 → alarm 事件（带 FAN_CONTROL_FAILED code）
      - 正常状态变化 → 不广播，前端通过 REST /api/control/fan 拉取
    """
    if not alarm:
        return
    try:
        from websocket.ws_manager import ws_manager
        with _state_lock:
            payload = asdict(_current_state)
        ws_manager.broadcast_alarm({
            "code": "FAN_CONTROL_FAILED",
            "message": f"风扇控制失败，当前态={payload.get('state')} err={payload.get('last_error')}",
            "timestamp": time.time(),
        })
    except Exception as exc:  # noqa: BLE001
        logger.debug("风扇告警广播失败（WS 未启动？）: %s", exc)


def cleanup() -> None:
    """进程退出时清理 GPIO。"""
    if _gpio_available:
        try:
            import Jetson.GPIO as GPIO  # type: ignore
            GPIO.cleanup()
        except Exception:  # noqa: BLE001
            try:
                import RPi.GPIO as GPIO  # type: ignore
                GPIO.cleanup()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    # 自检：mock 模式下验证幂等 + 重试
    settings.control_mock = True
    r1 = control_fan("on", source="test")
    print("开风扇:", r1)
    r2 = control_fan("on", source="test")  # 幂等
    print("幂等再开:", r2)
    r3 = control_fan("off", source="test")
    print("关风扇:", r3)
    print("当前状态:", get_fan_state())
    cleanup()
