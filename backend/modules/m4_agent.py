"""
M4 Agent —— LangGraph 状态机空壳 (Day 1 脚手架)

对应 plan.md Day 1 任务 5：LangGraph 项目脚手架 — Agent 空壳可调用
完整状态图实现见 Day 3（规范 §3.5）：
  START → intent_understanding → tool_planning → tool_execution → synthesis
        → decision → trace_logging → END
  降级分支：LLM_TIMEOUT(5s) → degraded_mode

Day 1 仅建立可调用的空壳与状态定义，具体节点逻辑 Day 3 填充。
"""

from __future__ import annotations

import logging
from typing import Any, TypedDict

logger = logging.getLogger(__name__)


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


# ---------------------------------------------------------------------------
# 节点空壳（Day 3 填充实现）
# ---------------------------------------------------------------------------

async def intent_understanding(state: AgentState) -> AgentState:
    """意图理解节点。Day 3 接入 Qwen-Max；超时 5s 进降级。"""
    logger.debug("[Agent] intent_understanding: %s", state.get("user_query"))
    state["intent"] = "unknown"  # 占位
    return state


async def tool_planning(state: AgentState) -> AgentState:
    """工具规划节点。Day 3 接入 LLM tool planning。"""
    state["planned_tools"] = []
    return state


async def tool_execution(state: AgentState) -> AgentState:
    """工具执行节点。Day 3 调用 m4_tools 中的 5 个工具，MAX_ITERATIONS=8。"""
    state["tool_results"] = []
    return state


async def synthesis(state: AgentState) -> AgentState:
    """综合推理节点。"""
    state["final_reply"] = ""
    return state


async def decision(state: AgentState) -> AgentState:
    """决策节点。"""
    state["actions"] = []
    return state


async def trace_logging(state: AgentState) -> AgentState:
    """决策链写入 agent_traces 表（D5）。"""
    return state


# ---------------------------------------------------------------------------
# 图构建（Day 3 完整实现）
# ---------------------------------------------------------------------------

def build_graph():  # type: ignore[no-untyped-def]
    """
    构建 LangGraph 状态图。
    Day 1 返回 None 占位；Day 3 用 langgraph.StateGraph 实现完整状态机与降级分支。
    """
    try:
        from langgraph.graph import StateGraph, END
    except ImportError:
        logger.warning("langgraph 未安装，Agent 图不可用（Day 1 脚手架阶段）")
        return None

    # Day 3 填充：
    # graph = StateGraph(AgentState)
    # graph.add_node("intent_understanding", intent_understanding)
    # graph.add_node("tool_planning", tool_planning)
    # ...
    # graph.add_edge(START, "intent_understanding")
    # graph.add_conditional_edges("intent_understanding", route_on_llm_timeout, {...})
    logger.info("LangGraph 状态图占位已创建（Day 3 完成实现）")
    return None


# ---------------------------------------------------------------------------
# 对外调用入口（Day 3 由 routes_agent.py 调用）
# ---------------------------------------------------------------------------

async def run_agent(session_id: str, user_query: str) -> AgentState:
    """
    Agent 调用入口。
    Day 1: 返回占位响应，验证调用链通畅。
    Day 3: 完整状态机执行 + 降级模式 + trace 写入。
    """
    logger.info("[Agent] 调用: session=%s query=%s", session_id, user_query)
    state: AgentState = {
        "session_id": session_id,
        "user_query": user_query,
        "intent": None,
        "planned_tools": [],
        "tool_results": [],
        "final_reply": "[Day 1 脚手架] Agent 空壳响应，Day 3 接入完整状态机",
        "actions": [],
        "degraded": False,
        "llm_available": True,
        "duration_ms": 0,
    }
    return state


if __name__ == "__main__":
    # 脚手架自检：验证空壳可调用
    import asyncio

    async def _test() -> None:
        result = await run_agent("sess_test", "当前温度如何？")
        print("[OK] Agent 空壳可调用:", result["final_reply"])

    asyncio.run(_test())
