"""
全局配置模块 (M0 公共服务)

对应《开发约束文档》§11.1：配置项统一放 config.py，禁止硬编码。
使用 pydantic-settings 从环境变量 / .env 文件加载。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """系统全局配置。所有配置项集中于此，禁止在业务代码中硬编码。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="INDUSTRIAL_AI_",
        extra="ignore",
    )

    # --- 运行环境 ---
    env: Literal["dev", "prod"] = "dev"
    log_level: str = "INFO"
    log_dir: str = "/var/log/industrial_ai"

    # --- Web 服务 (M6) ---
    web_host: str = "0.0.0.0"
    web_port: int = 8080
    # HTTPS 自签名证书（约束 §7.3）
    ssl_cert: str | None = None
    ssl_key: str | None = None

    # --- 数据存储 (M0) ---
    sqlite_path: str = "/var/lib/industrial_ai/sqlite/industrial_ai.db"
    image_archive_dir: str = "/var/lib/industrial_ai/images"
    report_dir: str = "/var/lib/industrial_ai/reports"
    data_retention_days: int = 7  # 约束 §8.2

    # --- JWT 认证 (M5 安全) ---
    # 密钥从 /etc/industrial_ai/secrets.conf 读取（约束 §7.1）
    jwt_secret: str = "dev_only_secret_change_in_prod"
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = 8  # 约束 §7.1

    # --- 视觉推理 (M1) ---
    # RTSP / USB 摄像头源
    camera_source: str = "rtsp://admin:admin@192.168.1.100:554/stream1"
    camera_fallback_usb: int = 0  # USB 摄像头索引
    capture_fps: int = 10          # 采集帧率（约束 §9: 后端 10fps）
    capture_timeout_ms: int = 500  # 约束 §4.4
    capture_max_retries: int = 3
    capture_fail_threshold: int = 30  # 约束 §4.4: 连续 30 帧失败标记不可用

    # YOLO11n 模型
    yolo_model_path: str = "models/yolo11n.engine"  # TensorRT Engine
    yolo_model_fallback: str = "models/yolo11n.pt"  # 备选权重
    defect_types: tuple[str, ...] = ("scratch", "dent", "crack", "stain")
    conf_high: float = 0.5   # 约束 §5: ≥0.5 fail
    conf_low: float = 0.3    # 约束 §5: 0.3~0.5 low_conf
    image_quality: int = 85  # 归档 JPEG 质量（约束 §8.2）

    # --- 传感器采集 (M2) ---
    sensor_interval_s: int = 1   # 约束 §9: sensor 1s 推送
    sensor_i2c_bus: int = 1
    # mock 模式（备选，plan.md §4 风险表）
    sensor_mock: bool = False

    # --- 健康评估 (M3) ---
    health_interval_s: int = 60  # 约束 §9: health 60s 推送
    health_temp_threshold: float = 45.0  # 规范 §3.3: 45℃ 起扣
    health_cpu_temp_alarm: float = 80.0  # 约束 §1.1 B6: >80℃ 告警

    # --- Agent (M4) ---（已迁移至云端 cloud/，以下字段仅保留兼容）
    llm_api_key: str = ""  # DeepSeek API key (云端使用，边缘端不再调用)
    llm_model: str = "deepseek-chat"
    llm_timeout_s: int = 5         # 约束 §4.1: 5s 超时进降级
    llm_max_iterations: int = 8    # 规范 §3.5: 防死循环
    agent_trace_retention: Literal["permanent"] = "permanent"  # 约束 §8.2

    # --- 自动控制 (M5) ---
    fan_gpio_pin: int = 18         # BOARD 编号
    # 规则引擎兜底阈值（约束 §4.2）
    rule_fan_on_temp: float = 50.0   # 温度>50℃ 且 LLM 不可达 → 开风扇
    rule_fan_off_temp: float = 40.0  # 温度<40℃ 且风扇已开 → 关风扇
    rule_check_interval_s: int = 5   # 约束 §4.2: 每 5s 检查
    control_retry_count: int = 3     # 约束 §4.3
    control_retry_delay_ms: int = 100
    control_mock: bool = False  # 非 Jetson 环境用 mock

    # --- WebSocket 推送 (M6) ---
    ws_detection_fps: int = 10  # 后端推送频率
    ws_render_fps: int = 2      # 前端节流（约束 §9）

    # --- 日志轮转 (G2) ---
    log_max_bytes: int = 10 * 1024 * 1024  # 10MB
    log_backup_count: int = 5


# 单例
settings = Settings()

# 开发环境覆盖：从项目本地路径读取密钥
if settings.env == "dev":
    _secrets_file = Path("/etc/industrial_ai/secrets.conf")
    if not _secrets_file.exists():
        # 开发环境用本地路径
        settings.sqlite_path = str(Path(__file__).parent.parent / "data" / "industrial_ai.db")
        settings.image_archive_dir = str(Path(__file__).parent.parent / "data" / "images")
        settings.report_dir = str(Path(__file__).parent.parent / "data" / "reports")
        settings.log_dir = str(Path(__file__).parent.parent / "logs")
