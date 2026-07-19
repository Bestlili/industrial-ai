"""
M4 Agent trace 写入（云端 SQLite）

对应 plan.md Day 3 任务：决策链写入 agent_traces 表。
规范 §D5: agent_traces 表结构，约束 §4.3: 决策可审计。

trace 表存云端 SQLite（cloud/data/agent_traces.db），与边缘端 DB 分离，
因为 Agent 跑在云端，断网时边缘端不应依赖此表。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path
from threading import Lock
from typing import Any

from cloud.config import cloud_settings

logger = logging.getLogger(__name__)

_DB_LOCK = Lock()
_DB_INITIALIZED = bool(cloud_settings.llm_api_key)  # 占位，真正初始化在 _init_db


def _db_path() -> str:
    return cloud_settings.sqlite_path


def _init_db() -> None:
    """创建 agent_traces 表（幂等）。"""
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return
    path = _db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with _DB_LOCK, sqlite3.connect(path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_traces (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                user_query TEXT,
                intent TEXT,
                planned_tools TEXT,    -- JSON
                tool_results TEXT,     -- JSON
                final_reply TEXT,
                actions TEXT,          -- JSON
                degraded INTEGER,
                llm_available INTEGER,
                duration_ms INTEGER,
                created_at REAL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_traces_session ON agent_traces(session_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_traces_created ON agent_traces(created_at DESC)"
        )
    _DB_INITIALIZED = True
    logger.info("agent_traces 表已初始化: %s", path)


async def save_trace(state: dict[str, Any]) -> int:
    """将 Agent 状态写入 trace 表，返回行 id。"""
    _init_db()
    path = _db_path()
    row = (
        state.get("session_id", ""),
        state.get("user_query", ""),
        state.get("intent"),
        json.dumps(state.get("planned_tools", []), ensure_ascii=False),
        json.dumps(state.get("tool_results", []), ensure_ascii=False),
        state.get("final_reply", ""),
        json.dumps(state.get("actions", []), ensure_ascii=False),
        1 if state.get("degraded") else 0,
        1 if state.get("llm_available") else 0,
        state.get("duration_ms", 0),
        state.get("started_at", time.time()),
    )
    with _DB_LOCK, sqlite3.connect(path) as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_traces
            (session_id, user_query, intent, planned_tools, tool_results,
             final_reply, actions, degraded, llm_available, duration_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            row,
        )
        return cur.lastrowid or 0


async def list_traces(limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
    """查询最近 trace（供 /api/agent/traces 用）。"""
    _init_db()
    path = _db_path()
    with _DB_LOCK, sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.execute(
            """
            SELECT id, session_id, user_query, intent, final_reply, actions,
                   degraded, llm_available, duration_ms, created_at
            FROM agent_traces
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        )
        rows = cur.fetchall()
    return [dict(r) for r in rows]


if __name__ == "__main__":
    import asyncio

    async def _test() -> None:
        _init_db()
        rid = await save_trace({
            "session_id": "test", "user_query": "hello",
            "intent": "general", "planned_tools": [], "tool_results": [],
            "final_reply": "ok", "actions": [], "degraded": False,
            "llm_available": False, "duration_ms": 10, "started_at": time.time(),
        })
        print("[OK] trace 写入 id=", rid)
        rows = await list_traces(5)
        print("[OK] trace 查询:", len(rows), "条")

    asyncio.run(_test())
