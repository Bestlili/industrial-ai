"""
SQLite 数据存储工具模块 (M0 公共服务)

对应 plan.md Day 1 任务 2：SQLite 初始化脚本、按日分表工具函数
严格遵循《技术规范说明书》§2.1 表结构（禁止修改表结构，约束 §3.3）
严格遵循《开发约束文档》§8：按日分表、7 天保留、WAL 模式

表结构:
  - 静态表: users / agent_traces / control_logs / health_scores
  - 按日分表: sensor_data_YYYYMMDD / detection_records_YYYYMMDD
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterator

from config import settings

_log = __import__("logging").getLogger(__name__)

# 连接锁（SQLite 写入需串行，WAL 模式下并发读不阻塞）
_write_lock = threading.Lock()


# ---------------------------------------------------------------------------
# 建表 SQL（规范 §2.1，禁止修改）
# ---------------------------------------------------------------------------

# 静态表（永久保留或按业务保留）
_STATIC_TABLES_SQL = """
-- 用户表
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,        -- bcrypt
    role          TEXT NOT NULL         -- 'viewer'|'operator'|'admin'
);

-- Agent 决策日志（永久保留，约束 §8.2）
CREATE TABLE IF NOT EXISTS agent_traces (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp     TEXT NOT NULL,
    session_id    TEXT NOT NULL,
    user_query    TEXT,
    tools_called  TEXT NOT NULL,        -- JSON array
    tool_results  TEXT NOT NULL,        -- JSON array of results
    final_reply   TEXT,
    llm_available INTEGER NOT NULL,     -- 1=正常, 0=降级模式
    duration_ms   INTEGER
);
CREATE INDEX IF NOT EXISTS idx_agent_traces_ts ON agent_traces(timestamp);
CREATE INDEX IF NOT EXISTS idx_agent_traces_session ON agent_traces(session_id);

-- 控制日志
CREATE TABLE IF NOT EXISTS control_logs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    action    TEXT NOT NULL,            -- 'fan_on'|'fan_off'
    source    TEXT NOT NULL,            -- 'agent'|'rule_engine'
    success   INTEGER NOT NULL,         -- 1=成功, 0=失败
    retries   INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_control_logs_ts ON control_logs(timestamp);

-- 健康评分记录
CREATE TABLE IF NOT EXISTS health_scores (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp        TEXT NOT NULL,
    score            INTEGER NOT NULL,  -- 0-100
    level            TEXT NOT NULL,     -- 'normal'|'attention'|'risk'
    temp_penalty     INTEGER,
    runtime_penalty  INTEGER,
    defect_penalty   INTEGER,
    trend            TEXT               -- 'up'|'down'|'stable'
);
CREATE INDEX IF NOT EXISTS idx_health_scores_ts ON health_scores(timestamp);
"""

# 按日分表模板（sensor_data_YYYYMMDD）
_SENSOR_TABLE_SQL_TEMPLATE = """
CREATE TABLE IF NOT EXISTS {table} (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp   TEXT NOT NULL,          -- ISO8601
    env_t       REAL,                   -- 环境温度 ℃
    humidity    REAL,                   -- 湿度 %
    light_level INTEGER,                -- 光敏 0-1023
    cpu_t       REAL,                   -- CPU 温度 ℃
    cpu_usage   REAL,                   -- CPU 占用率 %
    pm25        REAL,                   -- PM2.5
    co2         REAL,                   -- CO₂
    tvoc        REAL,                   -- TVOC
    pressure    REAL,                   -- 大气压
    pir         INTEGER,                -- 人体红外 0/1
    flame       INTEGER                 -- 火焰 0/1
);
CREATE INDEX IF NOT EXISTS idx_{table}_ts ON {table}(timestamp);
"""

# 按日分表模板（detection_records_YYYYMMDD）
_DETECTION_TABLE_SQL_TEMPLATE = """
CREATE TABLE IF NOT EXISTS {table} (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp   TEXT NOT NULL,
    image_id    TEXT NOT NULL,          -- '20260718_203001_001'
    type        TEXT NOT NULL,          -- 'scratch'|'dent'|'crack'|'stain'
    confidence  REAL NOT NULL,          -- 0.0-1.0
    status      TEXT NOT NULL,          -- 'pass'|'fail'|'low_conf'
    image_path  TEXT                    -- 仅 fail 归档
);
CREATE INDEX IF NOT EXISTS idx_{table}_ts ON {table}(timestamp);
CREATE INDEX IF NOT EXISTS idx_{table}_status ON {table}(status);
CREATE INDEX IF NOT EXISTS idx_{table}_image ON {table}(image_id);
"""


# ---------------------------------------------------------------------------
# 连接管理
# ---------------------------------------------------------------------------

def _get_db_path() -> Path:
    """返回 SQLite 数据库文件路径。"""
    db_path = Path(settings.sqlite_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path


def get_connection() -> sqlite3.Connection:
    """
    获取一个 SQLite 连接（WAL 模式，row_factory 为 dict）。
    调用方应在 with 语句中使用 get_connection_ctx()。
    """
    conn = sqlite3.connect(
        str(_get_db_path()),
        timeout=30.0,           # 写入等待超时
        check_same_thread=False, # 跨线程使用（配合 _write_lock）
        isolation_level=None,    # 自动提交
    )
    conn.row_factory = sqlite3.Row
    # 启用 WAL（约束 §1.3、§8）
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")  # WAL 下 NORMAL 足够
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    """连接上下文管理器，自动关闭。"""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 按日分表工具函数
# ---------------------------------------------------------------------------

def sensor_table_name(d: date) -> str:
    """返回某日的传感器分表名：sensor_data_YYYYMMDD。"""
    return f"sensor_data_{d.strftime('%Y%m%d')}"


def detection_table_name(d: date) -> str:
    """返回某日的检测记录分表名：detection_records_YYYYMMDD。"""
    return f"detection_records_{d.strftime('%Y%m%d')}"


def ensure_daily_tables(d: date) -> None:
    """
    确保某日的两张分表存在（幂等）。
    应在写入前调用，或由初始化脚本预创建当日表。
    """
    sensor_tbl = sensor_table_name(d)
    detection_tbl = detection_table_name(d)
    with get_conn() as conn, _write_lock:
        conn.execute(_SENSOR_TABLE_SQL_TEMPLATE.format(table=sensor_tbl))
        conn.execute(_DETECTION_TABLE_SQL_TEMPLATE.format(table=detection_tbl))
    _log.debug("已确保分表存在: %s, %s", sensor_tbl, detection_tbl)


def ensure_today_tables() -> None:
    """确保今日分表存在。服务启动时调用。"""
    ensure_daily_tables(date.today())


def list_daily_tables(conn: sqlite3.Connection, prefix: str) -> list[str]:
    """列出所有匹配前缀的按日分表名。"""
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE ? ORDER BY name;",
        (f"{prefix}_%",),
    ).fetchall()
    return [r["name"] for r in rows]


def parse_table_date(table_name: str) -> date | None:
    """从分表名解析日期，失败返回 None。"""
    try:
        suffix = table_name.rsplit("_", 1)[-1]
        return datetime.strptime(suffix, "%Y%m%d").date()
    except (ValueError, IndexError):
        return None


# ---------------------------------------------------------------------------
# 初始化与清理
# ---------------------------------------------------------------------------

def init_static_tables() -> None:
    """创建所有静态表（幂等）。服务启动时调用。"""
    with get_conn() as conn, _write_lock:
        conn.executescript(_STATIC_TABLES_SQL)
    _log.info("静态表初始化完成")


def init_db() -> None:
    """
    完整初始化数据库：
    1. 创建静态表
    2. 创建今日分表
    """
    init_static_tables()
    ensure_today_tables()
    _log.info("数据库初始化完成: %s", _get_db_path())


def cleanup_old_tables(retention_days: int = 7) -> int:
    """
    清理超过保留期的按日分表（约束 §8.3：每日凌晨 02:00 执行）。
    返回删除的表数量。
    """
    cutoff = date.today() - timedelta(days=retention_days)
    dropped = 0
    with get_conn() as conn, _write_lock:
        for prefix in ("sensor_data", "detection_records"):
            for tbl in list_daily_tables(conn, prefix):
                d = parse_table_date(tbl)
                if d is not None and d < cutoff:
                    conn.execute(f"DROP TABLE IF EXISTS {tbl};")
                    dropped += 1
                    _log.info("已删除过期分表: %s (日期 %s)", tbl, d)
    return dropped


def cleanup_old_images(retention_days: int = 7) -> int:
    """
    清理超过保留期的缺陷图像文件（约束 §8.3）。
    返回删除的文件数量。
    """
    cutoff = date.today() - timedelta(days=retention_days)
    img_dir = Path(settings.image_archive_dir)
    if not img_dir.exists():
        return 0
    removed = 0
    for f in img_dir.glob("*.jpg"):
        # 文件名格式: YYYYMMDD_HHMMSS_NNN.jpg
        try:
            date_str = f.stem.split("_")[0]
            fdate = datetime.strptime(date_str, "%Y%m%d").date()
            if fdate < cutoff:
                f.unlink()
                removed += 1
        except (ValueError, IndexError):
            continue
    if removed:
        _log.info("已删除过期缺陷图像 %d 个", removed)
    return removed


# ---------------------------------------------------------------------------
# CLI 入口（建表脚本）
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    import logging

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="SQLite 初始化与清理工具")
    parser.add_argument("--init", action="store_true", help="初始化数据库（静态表 + 今日分表）")
    parser.add_argument("--cleanup", action="store_true", help="清理 7 天前的分表与图像")
    parser.add_argument("--seed-user", action="store_true", help="创建默认 admin 用户")
    args = parser.parse_args()

    if args.init or not (args.cleanup or args.seed_user):
        init_db()
        print(f"[OK] 数据库已初始化: {settings.sqlite_path}")

    if args.seed_user:
        import bcrypt
        with get_conn() as conn, _write_lock:
            for username, pwd, role in [
                ("admin", "admin123", "admin"),
                ("operator", "operator123", "operator"),
                ("viewer", "viewer123", "viewer"),
            ]:
                pw_hash = bcrypt.hashpw(pwd.encode(), bcrypt.gensalt()).decode()
                conn.execute(
                    "INSERT OR IGNORE INTO users(username, password_hash, role) VALUES(?,?,?);",
                    (username, pw_hash, role),
                )
        print("[OK] 默认用户已创建: admin/operator/viewer")

    if args.cleanup:
        n = cleanup_old_tables()
        m = cleanup_old_images()
        print(f"[OK] 清理完成: 删除 {n} 张分表, {m} 个图像")
