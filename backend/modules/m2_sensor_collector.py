"""
M2 状态监测 —— 传感器采集线程模块

对应 plan.md Day 2 任务 5、6：
  - 传感器采集线程（温湿度/光照/CPU 温度/占用率）
  - 数据合理性校验

约束 §3.2：M2 不得反向调用 M4 / M3，不得直接调用 M1（通过 M0 中转）
约束 §9：sensor 事件 1s 推送
约束 §1.3：禁止本地 LLM；传感器读取走 I2C/SPI/GPIO 或 mock
"""

from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Optional

from config import settings
from db import ensure_today_tables, get_conn, _write_lock

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 传感器读数数据结构（对应 db.py sensor_data_YYYYMMDD 表）
# ---------------------------------------------------------------------------

@dataclass
class SensorReading:
    """单次传感器读数。"""
    timestamp: str            # ISO8601
    env_t: Optional[float]    # 环境温度 ℃
    humidity: Optional[float] # 湿度 %
    light_level: Optional[int]  # 光敏 0-1023
    cpu_t: Optional[float]    # CPU 温度 ℃
    cpu_usage: Optional[float]  # CPU 占用率 %
    pm25: Optional[float]
    co2: Optional[float]
    tvoc: Optional[float]
    pressure: Optional[float]
    pir: Optional[int]       # 0/1
    flame: Optional[int]     # 0/1
    valid: bool = True       # 合理性校验结果
    invalid_reason: str = ""


# ---------------------------------------------------------------------------
# 合理性校验阈值
# ---------------------------------------------------------------------------

_VALID_RANGES = {
    "env_t":      (-20.0, 80.0),    # ℃
    "humidity":   (0.0, 100.0),     # %
    "light_level": (0, 1023),
    "cpu_t":      (0.0, 110.0),     # ℃（>80 报警，>110 视为异常）
    "cpu_usage":  (0.0, 100.0),
    "pm25":       (0.0, 1000.0),
    "co2":        (300.0, 5000.0),
    "tvoc":       (0.0, 60000.0),
    "pressure":   (800.0, 1100.0),  # hPa
    "pir":        (0, 1),
    "flame":      (0, 1),
}


def validate_reading(reading: SensorReading) -> tuple[bool, str]:
    """
    数据合理性校验。返回 (是否合法, 不合法字段说明)。
    越界值不抛异常，标记为 invalid 但仍记录，便于排查传感器故障。
    """
    data = asdict(reading)
    for field_name, (low, high) in _VALID_RANGES.items():
        value = data.get(field_name)
        if value is None:
            continue
        try:
            if value < low or value > high:
                return False, f"{field_name}={value} 超出合理范围 [{low}, {high}]"
        except TypeError as exc:
            return False, f"{field_name} 类型异常: {exc}"
    return True, ""


# ---------------------------------------------------------------------------
# 传感器硬件读取（I2C/SPI）+ mock 回退
# ---------------------------------------------------------------------------

class SensorHardware:
    """传感器硬件抽象。Jetson 上走 I2C/SPI，非 Jetson 走 mock。"""

    def __init__(self, mock: bool = False) -> None:
        self.mock = mock
        self._i2c_available = False
        if not mock:
            try:
                import smbus2  # type: ignore  # noqa: F401
                self._i2c_available = True
                logger.info("I2C 总线可用 (smbus2)")
            except ImportError:
                logger.warning("smbus2 未安装，传感器走 mock 模式")
                self.mock = True

    def read(self) -> SensorReading:
        """读取一次传感器。"""
        if self.mock:
            return self._read_mock()
        return self._read_hw()

    def _read_mock(self) -> SensorReading:
        """生成模拟读数（用于开发/非 Jetson 环境）。"""
        return SensorReading(
            timestamp=datetime.now().isoformat(),
            env_t=round(random.uniform(20.0, 35.0), 2),
            humidity=round(random.uniform(30.0, 70.0), 2),
            light_level=random.randint(100, 900),
            cpu_t=round(random.uniform(45.0, 75.0), 2),
            cpu_usage=round(random.uniform(10.0, 60.0), 2),
            pm25=round(random.uniform(5.0, 50.0), 2),
            co2=round(random.uniform(400.0, 800.0), 2),
            tvoc=round(random.uniform(50.0, 400.0), 2),
            pressure=round(random.uniform(990.0, 1015.0), 2),
            pir=random.randint(0, 1),
            flame=0,
        )

    def _read_hw(self) -> SensorReading:
        """
        从真实传感器读取（Jetson I2C）。
        Day 2 仅实现骨架，具体传感器型号（SHT30/BMP280/MQ135）按硬件接线填入。
        """
        try:
            import smbus2  # type: ignore
            bus = smbus2.SMBus(settings.sensor_i2c_bus)

            # SHT30 温湿度（地址 0x44）—— 软复位 + 单次测量
            try:
                bus.write_i2c_block_data(0x44, 0x24, [0x00])
                time.sleep(0.015)
                data = bus.read_i2c_block_data(0x44, 0x00, 6)
                env_t = -45 + 175 * ((data[0] << 8 | data[1]) / 65535.0)
                humidity = 100 * ((data[3] << 8 | data[4]) / 65535.0)
            except Exception:  # noqa: BLE001
                env_t, humidity = None, None

            # CPU 温度（Jetson thermal zone）
            cpu_t = self._read_cpu_temp()
            cpu_usage = self._read_cpu_usage()

            bus.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("硬件读取失败，回退 mock: %s", exc)
            return self._read_mock()

        return SensorReading(
            timestamp=datetime.now().isoformat(),
            env_t=round(env_t, 2) if env_t is not None else None,
            humidity=round(humidity, 2) if humidity is not None else None,
            light_level=None,
            cpu_t=cpu_t,
            cpu_usage=cpu_usage,
            pm25=None, co2=None, tvoc=None, pressure=None,
            pir=0, flame=0,
        )

    @staticmethod
    def _read_cpu_temp() -> Optional[float]:
        """读取 Jetson CPU 温度（thermal zone 0）。"""
        try:
            with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
                return round(int(f.read().strip()) / 1000.0, 2)
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _read_cpu_usage() -> Optional[float]:
        """读取 CPU 占用率（/proc/stat 两次采样）。"""
        try:
            def sample() -> tuple[int, int]:
                with open("/proc/stat", "r") as f:
                    line = f.readline()
                parts = line.split()[1:]
                vals = [int(x) for x in parts]
                idle = sum(vals[3:5])
                total = sum(vals)
                return idle, total

            idle1, total1 = sample()
            time.sleep(0.05)
            idle2, total2 = sample()
            if total2 == total1:
                return 0.0
            usage = (1.0 - (idle2 - idle1) / (total2 - total1)) * 100.0
            return round(max(0.0, min(100.0, usage)), 2)
        except Exception:  # noqa: BLE001
            return None


# ---------------------------------------------------------------------------
# 采集线程
# ---------------------------------------------------------------------------

class SensorCollector:
    """
    后台线程：按 sensor_interval_s 周期采集传感器数据，
    做合理性校验后写入 SQLite 按日分表，并缓存最新读数供 WebSocket 推送。

    约束 §9：sensor 事件 1s 推送
    约束 §3.2：本模块不得反向调用 M4 / M3 / M1
    """

    def __init__(self, interval_s: Optional[int] = None, mock: Optional[bool] = None) -> None:
        self.interval_s = settings.sensor_interval_s if interval_s is None else int(interval_s)
        self._mock = settings.sensor_mock if mock is None else bool(mock)
        self._hw = SensorHardware(mock=self._mock)
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._latest: Optional[SensorReading] = None
        self._listeners: list = []  # 推送回调列表
        self._total_samples = 0
        self._invalid_samples = 0

    # ---------------- 生命周期 ----------------

    def start(self) -> bool:
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._collect_loop,
            name="sensor-collector",
            daemon=True,
        )
        self._thread.start()
        logger.info("传感器采集线程已启动 interval=%ds mock=%s", self.interval_s, self._mock)
        return True

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    # ---------------- 监听器（供 WebSocket 订阅） ----------------

    def add_listener(self, callback) -> None:
        """注册一个推送回调：callback(reading: SensorReading) -> None。"""
        with self._lock:
            self._listeners.append(callback)

    def remove_listener(self, callback) -> None:
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def get_latest(self) -> Optional[SensorReading]:
        with self._lock:
            return self._latest

    # ---------------- 采集循环 ----------------

    def _collect_loop(self) -> None:
        while not self._stop_event.is_set():
            loop_start = time.monotonic()

            reading = self._hw.read()
            ok, reason = validate_reading(reading)
            reading.valid = ok
            reading.invalid_reason = reason

            self._total_samples += 1
            if not ok:
                self._invalid_samples += 1
                logger.warning("传感器读数异常: %s (reason=%s)", reading.timestamp, reason)

            # 缓存最新
            with self._lock:
                self._latest = reading
                listeners = list(self._listeners)

            # 写入 SQLite（按日分表）
            try:
                self._persist(reading)
            except Exception:  # noqa: BLE001
                logger.exception("传感器数据写入失败")

            # 通知监听器（WebSocket 推送）
            for cb in listeners:
                try:
                    cb(reading)
                except Exception:  # noqa: BLE001
                    logger.exception("传感器监听器回调异常")

            # 周期等待
            spent = time.monotonic() - loop_start
            remaining = self.interval_s - spent
            if remaining > 0:
                self._stop_event.wait(remaining)

    def _persist(self, reading: SensorReading) -> None:
        """写入 sensor_data_YYYYMMDD 分表。"""
        ensure_today_tables()
        from db import sensor_table_name
        from datetime import date
        tbl = sensor_table_name(date.today())
        with get_conn() as conn, _write_lock:
            conn.execute(
                f"""INSERT INTO {tbl}
                (timestamp, env_t, humidity, light_level, cpu_t, cpu_usage,
                 pm25, co2, tvoc, pressure, pir, flame)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    reading.timestamp, reading.env_t, reading.humidity,
                    reading.light_level, reading.cpu_t, reading.cpu_usage,
                    reading.pm25, reading.co2, reading.tvoc, reading.pressure,
                    reading.pir, reading.flame,
                ),
            )

    # ---------------- 状态 ----------------

    def status(self) -> dict:
        return {
            "interval_s": self.interval_s,
            "mock": self._mock,
            "total_samples": self._total_samples,
            "invalid_samples": self._invalid_samples,
            "has_latest": self._latest is not None,
        }


# ---------------------------------------------------------------------------
# 单例
# ---------------------------------------------------------------------------

sensor_collector = SensorCollector()


# ---------------------------------------------------------------------------
# CLI 自测
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="M2 传感器采集自测")
    parser.add_argument("--seconds", type=int, default=10, help="采集时长（秒）")
    parser.add_argument("--mock", action="store_true", help="强制 mock 模式")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    collector = SensorCollector(mock=args.mock or settings.sensor_mock)
    collector.start()

    def on_reading(r: SensorReading) -> None:
        print(f"[{r.timestamp}] valid={r.valid} env_t={r.env_t} hum={r.humidity} "
              f"cpu_t={r.cpu_t} cpu_usage={r.cpu_usage} light={r.light_level}")
        if not r.valid:
            print(f"  ↳ invalid: {r.invalid_reason}")

    collector.add_listener(on_reading)

    try:
        time.sleep(args.seconds)
    finally:
        collector.stop()
        print("\n==== 采集状态 ====")
        for k, v in collector.status().items():
            print(f"  {k}: {v}")
