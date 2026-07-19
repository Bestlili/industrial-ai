"""
M4 Agent 工具实现（云端，边云协同架构 B）

对应 plan.md Day 3 任务：填充 5 个工具实现并接入 LangGraph。
规范 §1.2 / §4.1 定义 5 个工具：
  - detect_defect(window)  → 边缘 M1 (HTTP /api/detection/summary)
  - get_temperature()      → 边缘 M2 (HTTP /api/sensor/latest)
  - evaluate_health()      → 边缘 M3 (HTTP /api/health/latest)
  - control_fan(state)     → 边缘 M5 (HTTP /api/control/fan)
  - generate_report(period)→ LLM API（降级时用模板渲染）

调用方向约束（约束 §3.2）：cloud M4 → edge_client → HTTP → edge M1/M2/M3/M5；
边缘端不得反向 import cloud.*，云端不得直接 import backend.modules.*。

所有工具均通过 asyncio.wait_for 强制超时，超时返回结构化错误而非抛异常，
保证 LangGraph 节点不会因单个工具卡死而中断整个对话。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, TypedDict

from cloud import edge_client

logger = logging.getLogger(__name__)


class ToolSpec(TypedDict):
    name: str
    description: str
    func: Callable[..., Any]
    timeout_ms: int


# ---------------------------------------------------------------------------
# 工具实现：调用 edge_client HTTP 访问边缘端
# ---------------------------------------------------------------------------

async def detect_defect(window: str = "last_1h") -> dict[str, Any]:
    """
    查询缺陷检测统计（调用边缘 M1）。
    规范 §4.1：返回 {count, pass, fail, low_conf, by_type, trend}，超时 800ms。
    """
    try:
        data = await asyncio.wait_for(
            edge_client.get_detection_summary(window),
            timeout=0.8,
        )
    except asyncio.TimeoutError:
        logger.warning("detect_defect 超时 window=%s", window)
        return {"error": "timeout", "window": window, "count": 0, "pass": 0, "fail": 0,
                "low_conf": 0, "by_type": {}, "trend": "unknown"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("detect_defect 调用失败: %s", exc)
        return {"error": str(exc), "window": window, "count": 0, "pass": 0, "fail": 0,
                "low_conf": 0, "by_type": {}, "trend": "unknown"}

    # 兼容边缘端返回字段
    if isinstance(data, dict):
        return {
            "count": data.get("count", 0),
            "pass": data.get("pass", 0),
            "fail": data.get("fail", 0),
            "low_conf": data.get("low_conf", 0),
            "by_type": data.get("by_type", {}),
            "trend": data.get("trend", "stable"),
            "window": window,
        }
    return {"error": "invalid_response", "window": window, "count": 0, "pass": 0,
            "fail": 0, "low_conf": 0, "by_type": {}, "trend": "unknown"}


async def get_temperature() -> dict[str, Any]:
    """
    获取当前温度与传感器读数（调用边缘 M2）。
    规范 §4.1：返回 {env_t, cpu_t, humidity, light_level, cpu_usage, timestamp}，超时 500ms。
    """
    try:
        data = await asyncio.wait_for(
            edge_client.get_sensor_latest(),
            timeout=0.5,
        )
    except asyncio.TimeoutError:
        logger.warning("get_temperature 超时")
        return {"error": "timeout", "env_t": 0.0, "cpu_t": 0.0, "humidity": 0.0,
                "light_level": 0, "cpu_usage": 0.0, "timestamp": ""}
    except Exception as exc:  # noqa: BLE001
        logger.warning("get_temperature 调用失败: %s", exc)
        return {"error": str(exc), "env_t": 0.0, "cpu_t": 0.0, "humidity": 0.0,
                "light_level": 0, "cpu_usage": 0.0, "timestamp": ""}

    if isinstance(data, dict):
        return {
            "env_t": data.get("env_t", data.get("env_temperature", 0.0)),
            "cpu_t": data.get("cpu_t", data.get("cpu_temperature", 0.0)),
            "humidity": data.get("humidity", 0.0),
            "light_level": data.get("light_level", 0),
            "cpu_usage": data.get("cpu_usage", 0.0),
            "timestamp": data.get("timestamp", ""),
        }
    return {"error": "invalid_response", "env_t": 0.0, "cpu_t": 0.0, "humidity": 0.0,
            "light_level": 0, "cpu_usage": 0.0, "timestamp": ""}


async def evaluate_health() -> dict[str, Any]:
    """
    评估设备健康度（调用边缘 M3）。
    规范 §4.1：返回 {score, level, trend, penalties, suggestion}，超时 500ms。
    """
    try:
        data = await asyncio.wait_for(
            edge_client.get_health_latest(),
            timeout=0.5,
        )
    except asyncio.TimeoutError:
        logger.warning("evaluate_health 超时")
        return {"error": "timeout", "score": -1, "level": "unknown",
                "trend": "unknown", "penalties": {}, "suggestion": "边缘端无响应"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("evaluate_health 调用失败: %s", exc)
        return {"error": str(exc), "score": -1, "level": "unknown",
                "trend": "unknown", "penalties": {}, "suggestion": "边缘端调用失败"}

    if isinstance(data, dict):
        score = data.get("score", 100)
        level = data.get("level", "normal")
        penalties = {
            "temp": data.get("temp_penalty", 0),
            "runtime": data.get("runtime_penalty", 0),
            "defect": data.get("defect_penalty", 0),
        }
        # 基于等级生成简短建议（LLM 不可用时由 Agent 节点进一步润色）
        if level == "risk":
            suggestion = "设备处于风险状态，建议立即检查散热与负载，必要时停机检修。"
        elif level == "attention":
            suggestion = "设备需要关注，建议加强监控频次并排查温度/缺陷趋势。"
        else:
            suggestion = "设备运行正常，保持当前监控策略。"
        return {
            "score": score,
            "level": level,
            "trend": data.get("trend", "stable"),
            "penalties": penalties,
            "suggestion": suggestion,
            "cpu_t": data.get("cpu_t", 0.0),
            "runtime_hours": data.get("runtime_hours", 0),
            "fail_count_1h": data.get("fail_count_1h", 0),
        }
    return {"error": "invalid_response", "score": -1, "level": "unknown",
            "trend": "unknown", "penalties": {}, "suggestion": ""}


async def control_fan(state: str, source: str = "agent") -> dict[str, Any]:
    """
    控制风扇（调用边缘 M5）。
    规范 §4.1：返回 {ok, actual_state, source, retries}，超时 1.5s。
    约束 §4.3：幂等 + 回读 + 3 次重试（由边缘端 M5 保证，云端仅转发）。
    """
    if state not in ("on", "off"):
        return {"ok": False, "error": "invalid_state", "actual_state": None,
                "source": source, "retries": 0}

    try:
        data = await asyncio.wait_for(
            edge_client.post_fan(action=state, source=source),
            timeout=1.5,
        )
    except asyncio.TimeoutError:
        logger.warning("control_fan 超时 state=%s", state)
        return {"ok": False, "error": "timeout", "actual_state": None,
                "source": source, "retries": 0}
    except Exception as exc:  # noqa: BLE001
        logger.warning("control_fan 调用失败: %s", exc)
        return {"ok": False, "error": str(exc), "actual_state": None,
                "source": source, "retries": 0}

    if isinstance(data, dict):
        return {
            "ok": bool(data.get("ok", data.get("code", 1) == 0)),
            "actual_state": data.get("actual_state", data.get("state", state)),
            "source": data.get("source", source),
            "retries": data.get("retries", 0),
        }
    return {"ok": False, "error": "invalid_response", "actual_state": None,
            "source": source, "retries": 0}


async def generate_report(period: str = "daily") -> dict[str, Any]:
    """
    生成维护报告（调用 LLM API，降级时用模板渲染）。
    规范 §4.1：返回 {report_text, report_path}，超时 10s。
    约束 §4.1：降级模式下暂停报告生成（此处改为模板兜底，保证可用）。
    """
    # 拉取边缘数据作为报告素材
    sensor = await get_temperature()
    health = await evaluate_health()
    detection = await detect_defect("last_24h" if period == "daily" else "last_7d")

    # 优先尝试 LLM 生成
    try:
        from cloud.modules.m4_agent import _llm_available, _call_llm_with_timeout
        if _llm_available():
            prompt = _build_report_prompt(period, sensor, health, detection)
            report_text = await _call_llm_with_timeout(prompt, timeout_s=10.0)
            if report_text:
                report_path = _save_report(period, report_text)
                return {"report_text": report_text, "report_path": report_path,
                        "source": "llm", "period": period}
        # LLM 不可用 → 模板降级
        logger.info("LLM 不可用，使用模板生成报告 period=%s", period)
    except Exception as exc:  # noqa: BLE001
        logger.warning("LLM 报告生成失败，降级到模板: %s", exc)

    report_text = _render_report_template(period, sensor, health, detection)
    report_path = _save_report(period, report_text)
    return {"report_text": report_text, "report_path": report_path,
            "source": "template", "period": period}


# ---------------------------------------------------------------------------
# 报告辅助：Prompt 构造 / 模板渲染 / 落盘
# ---------------------------------------------------------------------------

def _build_report_prompt(period: str, sensor: dict, health: dict, detection: dict) -> str:
    """构造 LLM 报告生成 Prompt。"""
    period_cn = "日报" if period == "daily" else "周报" if period == "weekly" else "报告"
    return (
        f"你是一名工业设备预测性维护工程师。请基于以下边缘端采集数据，"
        f"生成一份结构化的{period_cn}，包含：1) 运行概况 2) 缺陷统计 3) 健康度评估 "
        f"4) 风险提示 5) 维护建议。用 Markdown 格式输出，不超过 600 字。\n\n"
        f"【传感器】{sensor}\n"
        f"【健康度】{health}\n"
        f"【检测统计】{detection}\n"
    )


def _render_report_template(period: str, sensor: dict, health: dict, detection: dict) -> str:
    """降级模板：LLM 不可用时用字符串模板生成报告（约束 §4.1 降级模式）。"""
    period_cn = "日报" if period == "daily" else "周报" if period == "weekly" else "报告"
    score = health.get("score", -1)
    level = health.get("level", "unknown")
    cpu_t = sensor.get("cpu_t", 0.0)
    env_t = sensor.get("env_t", 0.0)
    fail = detection.get("fail", 0)
    total = detection.get("count", 0)
    pass_n = detection.get("pass", 0)
    yield_rate = (pass_n / total * 100) if total > 0 else 0.0

    if level == "risk":
        risk_tip = "⚠️ 健康度低于 60，存在较高故障风险，建议立即排查散热与负载。"
    elif level == "attention":
        risk_tip = "⚡ 健康度处于关注区间，建议加强监控频次。"
    else:
        risk_tip = "✅ 设备运行状态正常。"

    return (
        f"# 工业质检与预测性维护{period_cn}\n\n"
        f"## 1. 运行概况\n"
        f"- CPU 温度: {cpu_t:.1f} °C\n"
        f"- 环境温度: {env_t:.1f} °C\n"
        f"- 湿度: {sensor.get('humidity', 0.0):.1f} %\n"
        f"- CPU 占用: {sensor.get('cpu_usage', 0.0):.1f} %\n\n"
        f"## 2. 缺陷统计\n"
        f"- 检测总数: {total}\n"
        f"- 合格: {pass_n}，不合格: {fail}\n"
        f"- 合格率: {yield_rate:.1f} %\n\n"
        f"## 3. 健康度评估\n"
        f"- 健康评分: {score} ({level})\n"
        f"- 温度惩罚: {health.get('penalties', {}).get('temp', 0)}\n"
        f"- 运行时长惩罚: {health.get('penalties', {}).get('runtime', 0)}\n"
        f"- 缺陷惩罚: {health.get('penalties', {}).get('defect', 0)}\n\n"
        f"## 4. 风险提示\n{risk_tip}\n\n"
        f"## 5. 维护建议\n{health.get('suggestion', '保持当前监控策略。')}\n\n"
        f"---\n*由模板降级生成（LLM 不可用）*\n"
    )


def _save_report(period: str, report_text: str) -> str:
    """将报告落盘到 cloud/data/reports/，返回相对路径。"""
    from datetime import datetime
    from pathlib import Path
    try:
        reports_dir = Path("cloud/data/reports")
        reports_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"report_{period}_{ts}.md"
        (reports_dir / filename).write_text(report_text, encoding="utf-8")
        return f"cloud/data/reports/{filename}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("报告落盘失败: %s", exc)
        return ""


# ---------------------------------------------------------------------------
# 工具注册表
# ---------------------------------------------------------------------------

TOOL_REGISTRY: dict[str, ToolSpec] = {
    "detect_defect": {
        "name": "detect_defect",
        "description": "查询指定时间窗口内的缺陷检测统计（window: last_1h/last_24h/last_7d）",
        "func": detect_defect,
        "timeout_ms": 800,
    },
    "get_temperature": {
        "name": "get_temperature",
        "description": "获取当前环境温度、CPU 温度、湿度、光照、CPU 占用",
        "func": get_temperature,
        "timeout_ms": 500,
    },
    "evaluate_health": {
        "name": "evaluate_health",
        "description": "评估设备健康度评分（0-100）与风险等级",
        "func": evaluate_health,
        "timeout_ms": 500,
    },
    "control_fan": {
        "name": "control_fan",
        "description": "控制风扇开关（state: on/off），幂等执行，3 次重试",
        "func": control_fan,
        "timeout_ms": 1500,
    },
    "generate_report": {
        "name": "generate_report",
        "description": "生成日报/周报（LLM 不可用时降级为模板）",
        "func": generate_report,
        "timeout_ms": 10000,
    },
}


def get_tool(name: str) -> ToolSpec | None:
    """按名获取工具规格。"""
    return TOOL_REGISTRY.get(name)


async def call_tool(name: str, **kwargs: Any) -> dict[str, Any]:
    """按名调用工具并强制注册表超时（供 LangGraph 节点使用）。"""
    spec = TOOL_REGISTRY.get(name)
    if spec is None:
        return {"error": f"unknown_tool: {name}"}
    func = spec["func"]
    timeout_s = spec["timeout_ms"] / 1000.0
    try:
        return await asyncio.wait_for(func(**kwargs), timeout=timeout_s)
    except asyncio.TimeoutError:
        return {"error": "tool_timeout", "tool": name, "timeout_ms": spec["timeout_ms"]}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "tool": name}


if __name__ == "__main__":
    # 自检：验证 5 个工具均已注册且签名可调用
    async def _test() -> None:
        assert len(TOOL_REGISTRY) == 5, "应有 5 个工具"
        for name, spec in TOOL_REGISTRY.items():
            print(f"  [OK] {name}: {spec['description']} (timeout {spec['timeout_ms']}ms)")
        # 不实际访问边缘端，仅验证 call_tool 错误处理
        r = await call_tool("unknown")
        assert "error" in r
        print("[OK] call_tool 错误处理正常:", r)

    asyncio.run(_test())
