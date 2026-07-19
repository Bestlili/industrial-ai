"""
云端配置 (边云协同架构 B)

跑在电脑上，从环境变量 / .env 加载。
前缀 INDUSTRIAL_AI_CLOUD_，避免与边缘端 backend/config.py 冲突。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class CloudSettings(BaseSettings):
    """云端服务配置。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="INDUSTRIAL_AI_CLOUD_",
        extra="ignore",
    )

    # --- 运行环境 ---
    env: Literal["dev", "prod"] = "dev"
    log_level: str = "INFO"

    # --- 云端 Web 服务 ---
    cloud_host: str = "0.0.0.0"
    cloud_port: int = 8081  # 与边缘端 8080 错开

    # --- 边缘端连接 (Jetson) ---
    # 边缘端 FastAPI 基址（局域网内 Jetson IP + 端口）
    edge_base_url: str = "http://192.168.1.108:8080"
    # 边缘端 WebSocket 基址（供 cloud 转发/订阅用）
    edge_ws_url: str = "ws://192.168.1.108:8080/ws"
    # 调边缘端 HTTP 的总超时（秒）
    edge_timeout_s: float = 3.0

    # --- LLM (DeepSeek 云 API，OpenAI 兼容协议) ---
    # API key；为空或无外网时自动进降级模式
    # DeepSeek: https://platform.deepseek.com 申请 sk-xxx
    llm_api_key: str = ""
    # DeepSeek 模型名：deepseek-chat (V3) / deepseek-reasoner (R1)
    llm_model: str = "deepseek-chat"
    llm_timeout_s: int = 5         # 约束 §4.1: 5s 超时进降级
    llm_max_iterations: int = 8    # 规范 §3.5: 防死循环
    # OpenAI 兼容 base_url；DeepSeek 官方端点
    llm_base_url: str = "https://api.deepseek.com/v1"
    # 调用协议：openai_compat（OpenAI 兼容 chat/completions）
    llm_provider: str = "openai_compat"

    # --- JWT 认证 (与边缘端共享同一套密钥) ---
    jwt_secret: str = "dev_only_secret_change_in_prod"
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = 8

    # --- 云端 SQLite (agent_traces / 报告缓存) ---
    # dev 自动落到项目 cloud/data/ 下
    sqlite_path: str = "/var/lib/industrial_ai/cloud/agent_traces.db"
    report_dir: str = "/var/lib/industrial_ai/cloud/reports"
    agent_trace_retention: Literal["permanent"] = "permanent"

    # --- 前端静态资源 ---
    # 生产环境由 cloud 挂载 frontend/dist
    frontend_dist: str = ""  # 留空则自动探测 ../frontend/dist


# 单例
cloud_settings = CloudSettings()

# 开发环境路径回退
if cloud_settings.env == "dev":
    _cloud_root = Path(__file__).parent
    if not Path(cloud_settings.sqlite_path).parent.exists():
        cloud_settings.sqlite_path = str(_cloud_root / "data" / "agent_traces.db")
    if not Path(cloud_settings.report_dir).parent.exists():
        cloud_settings.report_dir = str(_cloud_root / "data" / "reports")
    if not cloud_settings.frontend_dist:
        _dist = _cloud_root.parent / "frontend" / "dist"
        if _dist.exists():
            cloud_settings.frontend_dist = str(_dist)
