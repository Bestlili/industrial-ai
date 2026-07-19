"""
M4 Agent —— LangGraph 状态机实现（云端，边云协同架构 B）

对应 plan.md Day 3 任务：完整状态机 + 降级模式 + trace 写入。
规范 §3.5 状态图：
  START → intent_understanding → tool_planning → tool_execution → synthesis
        → decision → trace_logging → END
  降级分支：LLM 超时 5s 或不可用 → degraded_mode（本地关键词匹配 + 规则）

约束：
  §1.3 禁止本地 LLM 权重 —— 仅通过 OpenAI 兼容协议调 DeepSeek 云 API
  §4.1 LLM 超时 5s 进降级，降级下 Agent 仍可用工具但综合由模板生成
  §4.2 安全回路不依赖 LLM —— 控制类工具调用边缘 M5，M5 内部规则引擎兜底
  §3.2 调用方向：cloud M4 → edge_client → HTTP → edge M1/M2/M3/M5
  §3.5 MAX_ITERATIONS=8 防死循环
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, TypedDict

from cloud.config import cloud_settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# LLM 调用封装（OpenAI 兼容协议调 DeepSeek，约束 §1.3 仅云 API）
# ---------------------------------------------------------------------------

_LLM_CLIENT: Any = None
_LLM_PROBES: bool = False  # 是否已完成可用性探测
_LLM_OK: bool = False


def _llm_available() -> bool:
    """返回 LLM 是否可用（API key 非空且探测成功）。"""
    global _LLM_PROBES, _LLM_OK
    if not cloud_settings.llm_api_key:
        return False
    # 不做主动探测，仅依据配置存在性；真正调用失败时进降级
    return True


async def _call_llm_with_timeout(prompt: str, timeout_s: float | None = None) -> str:
    """
    调用 DeepSeek（OpenAI 兼容 chat/completions），超时返回空串（触发降级）。
    使用同步接口 + asyncio.to_thread 桥接到异步。
    """
    if not _llm_available():
        return ""
    timeout = timeout_s or cloud_settings.llm_timeout_s
    try:
        return await asyncio.wait_for(_call_deepseek(prompt), timeout=timeout)
    except asyncio.TimeoutError:
        logger.warning("LLM 调用超时 %.1fs，进降级", timeout)
        return ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("LLM 调用失败，进降级: %s", exc)
        return ""


async def _call_deepseek(prompt: str) -> str:
    """DeepSeek OpenAI 兼容调用包装为异步。

    优先使用 openai SDK（若已安装），否则回退到 httpx 直接 POST
    /v1/chat/completions。两种方式都走 cloud_settings.llm_base_url。
    """
    def _sync() -> str:
        # 优先 openai SDK
        try:
            from openai import OpenAI
            client = OpenAI(
                api_key=cloud_settings.llm_api_key,
                base_url=cloud_settings.llm_base_url or "https://api.deepseek.com/v1",
            )
            resp = client.chat.completions.create(
                model=cloud_settings.llm_model or "deepseek-chat",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                stream=False,
            )
            return resp.choices[0].message.content or ""
        except ImportError:
            pass
        # 回退 httpx
        import httpx
        url = (cloud_settings.llm_base_url or "https://api.deepseek.com/v1").rstrip("/")
        if not url.endswith("/chat/completions"):
            url = url + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {cloud_settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": cloud_settings.llm_model or "deepseek-chat",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "stream": False,
        }
        with httpx.Client(timeout=cloud_settings.llm_timeout_s) as c:
            r = c.post(url, headers=headers, json=payload)
            if r.status_code != 200:
                logger.warning("deepseek 返回非 200: %s %s", r.status_code, r.text[:200])
                return ""
            data = r.json()
            try:
                return data["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError):
                logger.warning("deepseek 响应格式异常: %s", str(data)[:200])
                return ""
    return await asyncio.to_thread(_sync)


# ---------------------------------------------------------------------------
# 状态定义（规范 §3.5 状态机）
# ---------------------------------------------------------------------------

class AgentState(TypedDict, total=False):
    """LangGraph 状态对象，在节点间传递。"""
    session_id: str
    user_query: str
    intent: str | None
    planned_tools: list[str]
    tool_results: list[dict[str, Any]]
    final_reply: str
    actions: list[str]
    degraded: bool
    llm_available: bool
    duration_ms: int
    started_at: float


# ---------------------------------------------------------------------------
# 意图理解 + 工具规划（LLM 驱动，降级走关键词匹配）
# ---------------------------------------------------------------------------

_INTENT_KEYWORDS = {
    "temperature": ["温度", "cpu", "发热", "散热", "humidity", "湿度", "sensor", "传感器"],
    "defect": ["缺陷", "检测", "不良", "合格率", "次品", "defect", "quality"],
    "health": ["健康", "状态", "评分", "health", "风险", "预测", "维护"],
    "fan_on": ["开风扇", "启动风扇", "散热开", "fan on", "turn on fan"],
    "fan_off": ["关风扇", "停止风扇", "fan off", "turn off fan"],
    "report": ["报告", "日报", "周报", "report", "总结"],
}


def _keyword_intent(query: str) -> tuple[str, list[str]]:
    """关键词匹配意图 + 推荐工具（降级模式用）。"""
    q = query.lower()
    for intent, kws in _INTENT_KEYWORDS.items():
        if any(k in q for k in kws):
            if intent == "temperature":
                return intent, ["get_temperature"]
            if intent == "defect":
                return intent, ["detect_defect"]
            if intent == "health":
                return intent, ["evaluate_health"]
            if intent == "fan_on":
                return intent, [("control_fan", {"state": "on"})]
            if intent == "fan_off":
                return intent, [("control_fan", {"state": "off"})]
            if intent == "report":
                return intent, ["generate_report"]
    return "general", ["get_temperature", "evaluate_health", "detect_defect"]


_PLANNING_PROMPT = (
    "你是工业质检 Agent 的工具规划器。可用工具：\n"
    "- detect_defect(window): 缺陷统计\n"
    "- get_temperature(): 温度/传感器\n"
    "- evaluate_health(): 健康度\n"
    "- control_fan(state): 风扇开关\n"
    "- generate_report(period): 生成报告\n\n"
    "用户问题: {query}\n"
    "请输出 JSON: {{\"intent\": \"...\", \"tools\": [\"tool1\", \"tool2\"]}}，"
    "工具参数默认即可。只输出 JSON，不要解释。"
)


async def intent_understanding(state: AgentState) -> AgentState:
    """意图理解节点。LLM 可用则调 LLM，否则关键词匹配。"""
    query = state.get("user_query", "")
    if state.get("llm_available"):
        prompt = _PLANNING_PROMPT.format(query=query)
        resp = await _call_llm_with_timeout(prompt)
        if resp:
            try:
                # 容忍前后多余文本
                start = resp.find("{")
                end = resp.rfind("}") + 1
                if start >= 0 and end > start:
                    plan = json.loads(resp[start:end])
                    state["intent"] = plan.get("intent", "general")
                    state["planned_tools"] = plan.get("tools", [])
                    return state
            except json.JSONDecodeError:
                logger.warning("LLM 规划 JSON 解析失败，降级到关键词")
        # LLM 无效响应 → 降级
        state["degraded"] = True
        state["llm_available"] = False

    intent, tools = _keyword_intent(query)
    state["intent"] = intent
    state["planned_tools"] = tools
    return state


async def tool_planning(state: AgentState) -> AgentState:
    """工具规划节点（意图理解已产出 planned_tools，此处做规范化）。"""
    planned = state.get("planned_tools") or []
    norm: list[Any] = []
    for item in planned:
        if isinstance(item, str):
            norm.append(item)
        elif isinstance(item, dict) and "name" in item:
            norm.append(item)
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            norm.append(item)  # (name, kwargs)
    # 防爆炸：约束 §3.5 MAX_ITERATIONS=8
    if len(norm) > cloud_settings.llm_max_iterations:
        norm = norm[: cloud_settings.llm_max_iterations]
    state["planned_tools"] = norm
    return state


# ---------------------------------------------------------------------------
# 工具执行（调用 m4_tools，MAX_ITERATIONS=8）
# ---------------------------------------------------------------------------

async def tool_execution(state: AgentState) -> AgentState:
    """顺序执行 planned_tools，结果写入 tool_results。"""
    from cloud.modules.m4_tools import call_tool

    results: list[dict[str, Any]] = []
    for item in state.get("planned_tools", []):
        if isinstance(item, str):
            name, kwargs = item, {}
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            name, kwargs = item
        elif isinstance(item, dict):
            name = item.get("name")
            kwargs = item.get("args", {})
        else:
            continue
        if not isinstance(name, str):
            continue
        logger.info("[Agent] 调用工具 %s kwargs=%s", name, kwargs)
        r = await call_tool(name, **kwargs)
        results.append({"tool": name, "kwargs": kwargs, "result": r})
        # 控制类工具记入 actions（约束 §4.3 可审计）
        if name == "control_fan":
            state.setdefault("actions", []).append(
                f"control_fan({kwargs.get('state')}) -> ok={r.get('ok')}"
            )
    state["tool_results"] = results
    return state


# ---------------------------------------------------------------------------
# 综合推理（LLM 生成自然语言回复，降级用模板）
# ---------------------------------------------------------------------------

_SYNTHESIS_PROMPT = (
    "你是工业质检与预测性维护 Agent。基于以下工具结果，"
    "用简洁中文回答用户问题。如果数据有 error 字段，请说明边缘端无响应。"
    "不要编造数据。不超过 200 字。\n\n"
    "用户问题: {query}\n"
    "工具结果: {results}\n"
)


async def synthesis(state: AgentState) -> AgentState:
    """综合推理节点。"""
    results = state.get("tool_results", [])
    query = state.get("user_query", "")

    if state.get("llm_available"):
        prompt = _SYNTHESIS_PROMPT.format(query=query, results=json.dumps(results, ensure_ascii=False))
        resp = await _call_llm_with_timeout(prompt, timeout_s=cloud_settings.llm_timeout_s)
        if resp:
            state["final_reply"] = resp.strip()
            return state
        # 超时 → 降级
        state["degraded"] = True
        state["llm_available"] = False

    # 降级模板综合
    state["final_reply"] = _degraded_synthesis(query, results)
    return state


def _degraded_synthesis(query: str, results: list[dict[str, Any]]) -> str:
    """降级模式：基于工具结果用模板拼装回复。"""
    if not results:
        return "（降级模式）边缘端暂无数据返回，请稍后重试。"
    parts: list[str] = []
    for r in results:
        name = r.get("tool")
        data = r.get("result", {})
        if "error" in data:
            parts.append(f"[{name}] 边缘端调用失败: {data['error']}")
            continue
        if name == "get_temperature":
            parts.append(
                f"温度: CPU {data.get('cpu_t', 0):.1f}°C, "
                f"环境 {data.get('env_t', 0):.1f}°C, "
                f"湿度 {data.get('humidity', 0):.1f}%, "
                f"CPU 占用 {data.get('cpu_usage', 0):.1f}%"
            )
        elif name == "detect_defect":
            total = data.get("count", 0)
            fail = data.get("fail", 0)
            rate = ((total - fail) / total * 100) if total else 0
            parts.append(f"检测: 共 {total} 件, 不合格 {fail}, 合格率 {rate:.1f}%")
        elif name == "evaluate_health":
            parts.append(
                f"健康度: {data.get('score', -1)} ({data.get('level', 'unknown')}); "
                f"{data.get('suggestion', '')}"
            )
        elif name == "control_fan":
            parts.append(
                f"风扇控制: {'成功' if data.get('ok') else '失败'}, "
                f"实际状态 {data.get('actual_state')}"
            )
        elif name == "generate_report":
            text = data.get("report_text", "")
            parts.append(f"报告已生成:\n{text}" if text else "报告生成失败")
    prefix = "（降级模式）" if not results else ""
    return prefix + "\n".join(parts)


# ---------------------------------------------------------------------------
# 决策节点（是否触发控制动作 / 告警）
# ---------------------------------------------------------------------------

async def decision(state: AgentState) -> AgentState:
    """决策节点：基于工具结果判断是否需要追加动作。"""
    actions = state.get("actions", [])
    for r in state.get("tool_results", []):
        data = r.get("result", {})
        # 健康度风险且未手动控制风扇 → 建议开风扇
        if r.get("tool") == "evaluate_health" and data.get("level") == "risk":
            has_fan = any("control_fan" in a for a in actions)
            if not has_fan:
                actions.append("suggest: control_fan(on) —— 健康度风险，建议散热")
    state["actions"] = actions
    return state


# ---------------------------------------------------------------------------
# trace 写入（D5 agent_traces 表，云端 SQLite）
# ---------------------------------------------------------------------------

async def trace_logging(state: AgentState) -> AgentState:
    """决策链写入 cloud SQLite agent_traces 表。"""
    try:
        from cloud.modules.m4_trace import save_trace
        await save_trace(state)
    except Exception as exc:  # noqa: BLE001
        logger.warning("trace 写入失败: %s", exc)
    return state


# ---------------------------------------------------------------------------
# LangGraph 构建
# ---------------------------------------------------------------------------

def build_graph():  # type: ignore[no-untyped-def]
    """构建 LangGraph 状态图。langgraph 未安装时返回 None。"""
    try:
        from langgraph.graph import StateGraph, END
    except ImportError:
        logger.warning("langgraph 未安装，Agent 图不可用")
        return None

    graph = StateGraph(AgentState)
    graph.add_node("intent_understanding", intent_understanding)
    graph.add_node("tool_planning", tool_planning)
    graph.add_node("tool_execution", tool_execution)
    graph.add_node("synthesis", synthesis)
    graph.add_node("decision", decision)
    graph.add_node("trace_logging", trace_logging)

    from langgraph.graph import START
    graph.add_edge(START, "intent_understanding")
    graph.add_edge("intent_understanding", "tool_planning")
    graph.add_edge("tool_planning", "tool_execution")
    graph.add_edge("tool_execution", "synthesis")
    graph.add_edge("synthesis", "decision")
    graph.add_edge("decision", "trace_logging")
    graph.add_edge("trace_logging", END)

    return graph.compile()


_GRAPH_CACHE: Any = None


def _get_graph() -> Any:
    global _GRAPH_CACHE
    if _GRAPH_CACHE is None:
        _GRAPH_CACHE = build_graph()
    return _GRAPH_CACHE


# ---------------------------------------------------------------------------
# 对外调用入口（由 cloud/main.py 的 /api/agent/chat 调用）
# ---------------------------------------------------------------------------

async def run_agent(session_id: str, user_query: str) -> AgentState:
    """
    Agent 调用入口。
    完整状态机执行 + 降级模式 + trace 写入。
    langgraph 不可用时退化为顺序执行节点。
    """
    started = time.time()
    logger.info("[Agent] 调用 session=%s query=%s", session_id, user_query)
    initial: AgentState = {
        "session_id": session_id or str(uuid.uuid4()),
        "user_query": user_query,
        "intent": None,
        "planned_tools": [],
        "tool_results": [],
        "final_reply": "",
        "actions": [],
        "degraded": False,
        "llm_available": _llm_available(),
        "duration_ms": 0,
        "started_at": started,
    }

    graph = _get_graph()
    if graph is not None:
        try:
            state = await graph.ainvoke(initial)
        except Exception as exc:  # noqa: BLE001
            logger.warning("LangGraph 执行失败，退化为顺序执行: %s", exc)
            state = await _sequential_run(initial)
    else:
        state = await _sequential_run(initial)

    state["duration_ms"] = int((time.time() - started) * 1000)
    logger.info("[Agent] 完成 degraded=%s duration=%dms",
                state.get("degraded"), state.get("duration_ms"))
    return state


async def _sequential_run(state: AgentState) -> AgentState:
    """langgraph 不可用时的顺序执行兜底。"""
    state = await intent_understanding(state)
    state = await tool_planning(state)
    state = await tool_execution(state)
    state = await synthesis(state)
    state = await decision(state)
    state = await trace_logging(state)
    return state


if __name__ == "__main__":
    async def _test() -> None:
        # 无 LLM key → 降级模式
        result = await run_agent("sess_test", "当前温度如何？")
        print("[OK] Agent 可调用 degraded=", result.get("degraded"))
        print("reply:", result.get("final_reply"))

    asyncio.run(_test())
