"""
M4 Agent 工具注册空壳 (Day 1 脚手架)

对应 plan.md Day 3 任务：Agent 工具注册（5 个工具）
规范 §1.2 / §4.1 定义 5 个工具：
  - detect_defect(window)  → M1
  - get_temperature()      → M2
  - evaluate_health()      → M3
  - control_fan(state)     → M5
  - generate_report(period)→ LLM API

Day 1 仅定义工具签名与注册表，Day 3 填充实现并接入 LangGraph。
调用方向约束（约束 §3.2）：M4 → M1/M2/M3/M5 允许；反向禁止。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, TypedDict

logger = logging.getLogger(__name__)


class ToolSpec(TypedDict):
    name: str
    description: str
    func: Callable[..., Any]
    timeout_ms: int


# ---------------------------------------------------------------------------
# 工具实现空壳（Day 3 填充，调用各模块）
# ---------------------------------------------------------------------------

async def detect_defect(window: str = "last_1h") -> dict[str, Any]:
    """
    查询缺陷检测统计（调用 M1）。
    规范 §4.1：返回 {count, pass, fail, low_conf, by_type, trend}，超时 500ms。
    """
    # Day 3: from backend.modules.m1_inference import get_detection_summary
    return {"count": 0, "pass": 0, "fail": 0, "low_conf": 0, "by_type": {}, "trend": "stable"}


async def get_temperature() -> dict[str, Any]:
    """
    获取当前温度与传感器读数（调用 M2）。
    规范 §4.1：返回 {env_t, cpu_t, humidity, light_level, cpu_usage, timestamp}，超时 100ms。
    """
    # Day 3: from backend.modules.m2_sensor import get_latest_sensor
    return {"env_t": 0.0, "cpu_t": 0.0, "humidity": 0.0, "light_level": 0, "cpu_usage": 0.0, "timestamp": ""}


async def evaluate_health() -> dict[str, Any]:
    """
    评估设备健康度（调用 M3）。
    规范 §4.1：返回 {score, level, trend, penalties, suggestion}，超时 200ms。
    """
    # Day 3: from backend.modules.m3_health import calculate_health
    return {"score": 100, "level": "normal", "trend": "stable", "penalties": {}, "suggestion": ""}


async def control_fan(state: str, source: str = "agent") -> dict[str, Any]:
    """
    控制风扇（调用 M5）。
    规范 §4.1：返回 {ok, actual_state, source, retries}，超时 1s。
    约束 §4.3：幂等 + 回读 + 3 次重试。
    """
    # Day 3: from backend.modules.m5_control import control_fan as _control
    return {"ok": True, "actual_state": state, "source": source, "retries": 0}


async def generate_report(period: str = "daily") -> dict[str, Any]:
    """
    生成维护报告（调用 LLM API）。
    规范 §4.1：返回 {report_text, report_path}，超时 10s。
    约束 §4.1：降级模式下暂停报告生成。
    """
    # Day 3: from backend.modules.m4_agent import call_llm
    return {"report_text": "", "report_path": ""}


# ---------------------------------------------------------------------------
# 工具注册表
# ---------------------------------------------------------------------------

TOOL_REGISTRY: dict[str, ToolSpec] = {
    "detect_defect": {
        "name": "detect_defect",
        "description": "查询指定时间窗口内的缺陷检测统计",
        "func": detect_defect,
        "timeout_ms": 500,
    },
    "get_temperature": {
        "name": "get_temperature",
        "description": "获取当前环境温度、CPU 温度、湿度、光照、CPU 占用",
        "func": get_temperature,
        "timeout_ms": 100,
    },
    "evaluate_health": {
        "name": "evaluate_health",
        "description": "评估设备健康度评分（0-100）与风险等级",
        "func": evaluate_health,
        "timeout_ms": 200,
    },
    "control_fan": {
        "name": "control_fan",
        "description": "控制风扇开关（on/off），幂等执行",
        "func": control_fan,
        "timeout_ms": 1000,
    },
    "generate_report": {
        "name": "generate_report",
        "description": "生成日报/周报（降级模式下不可用）",
        "func": generate_report,
        "timeout_ms": 10000,
    },
}


def get_tool(name: str) -> ToolSpec | None:
    """按名获取工具规格。"""
    return TOOL_REGISTRY.get(name)


if __name__ == "__main__":
    # 脚手架自检：验证 5 个工具均已注册
    import asyncio

    async def _test() -> None:
        assert len(TOOL_REGISTRY) == 5, "应有 5 个工具"
        for name, spec in TOOL_REGISTRY.items():
            print(f"  [OK] {name}: {spec['description']} (timeout {spec['timeout_ms']}ms)")
        # 验证空壳可调用
        r = await get_temperature()
        print("[OK] 工具空壳可调用:", r)

    asyncio.run(_test())
