"""
M1 视觉质检 —— 摄像头采集模块

对应 plan.md Day 2 任务 1：
  - RTSP 拉流 + USB 读帧 + 帧率控制
  - 500ms 超时 + 连续 30 帧失败 → 标记"采集不可用"（约束 §4.4）
  - 线程化读帧，禁止采集阻塞整条流水线（约束 §4.4）

调用方向（约束 §3.2）：
  - M6 / M4 可调用本模块读取帧
  - 本模块不得反向调用 M4 / M3
  - 本模块不得直接调用 M2（通过 M0 中转）
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import cv2
import numpy as np

from config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 采集状态
# ---------------------------------------------------------------------------

@dataclass
class CaptureStatus:
    """采集器运行状态（供 Web 读取展示）。"""
    available: bool = True            # 是否可用（连续 30 帧失败 → False）
    source_type: str = "unknown"      # "rtsp" | "usb" | "mock"
    source_url: str = ""
    fps_actual: float = 0.0           # 实际帧率
    consecutive_failures: int = 0     # 连续失败帧数
    total_frames: int = 0             # 累计成功帧数
    total_failures: int = 0           # 累计失败帧数
    last_error: str = ""
    last_frame_at: Optional[str] = None  # ISO8601
    started_at: Optional[str] = None


# ---------------------------------------------------------------------------
# 线程化视频采集器
# ---------------------------------------------------------------------------

class ThreadedCamera:
    """
    后台线程持续读帧，主线程通过 read() 在 500ms 内取最新帧。

    约束 §4.4：
      - cv2.VideoCapture.read() 必须线程化 + 500ms 超时
      - 连续 30 帧失败 → 标记"采集不可用"
      - 禁止采集阻塞导致整条流水线卡死
    """

    def __init__(
        self,
        source: str,
        source_type: str = "rtsp",
        target_fps: int = 10,
        timeout_ms: int = 500,
        fail_threshold: int = 30,
    ) -> None:
        self.source = source
        self.source_type = source_type
        self.target_fps = max(1, int(target_fps))
        self.timeout_ms = int(timeout_ms)
        self.fail_threshold = int(fail_threshold)

        self._cap: Optional[cv2.VideoCapture] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._frame: Optional[np.ndarray] = None
        self._frame_ts: float = 0.0
        self._frame_event = threading.Event()  # 用于通知新帧到达

        self.status = CaptureStatus(
            available=True,
            source_type=source_type,
            source_url=source,
        )

    # ---------------- 生命周期 ----------------

    def start(self) -> bool:
        """打开摄像头并启动后台读帧线程。返回是否成功打开。"""
        try:
            if self.source_type == "usb":
                # USB 摄像头：source 是索引（字符串数字）
                idx = int(self.source)
                self._cap = cv2.VideoCapture(idx, cv2.CAP_V4L2)
            else:
                # RTSP / 文件 / 视频流
                self._cap = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG)
                # 降低 RTSP 缓冲延迟
                self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            if not self._cap.isOpened():
                logger.error("摄像头打开失败: source=%s type=%s", self.source, self.source_type)
                self.status.available = False
                self.status.last_error = "摄像头打开失败"
                return False
        except Exception as exc:  # noqa: BLE001
            logger.exception("摄像头初始化异常")
            self.status.available = False
            self.status.last_error = f"初始化异常: {exc}"
            return False

        self.status.started_at = datetime.now().isoformat()
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._read_loop,
            name=f"camera-{self.source_type}",
            daemon=True,
        )
        self._thread.start()
        logger.info("采集线程已启动: %s (%s) @ %dfps", self.source, self.source_type, self.target_fps)
        return True

    def stop(self) -> None:
        """停止采集线程并释放摄像头。"""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:  # noqa: BLE001
                logger.warning("摄像头 release 异常", exc_info=True)
            self._cap = None
        logger.info("采集线程已停止: %s", self.source)

    # ---------------- 后台读帧循环 ----------------

    def _read_loop(self) -> None:
        """后台线程：按目标帧率持续读帧，更新共享缓冲。"""
        interval = 1.0 / self.target_fps
        fps_counter_frames = 0
        fps_counter_ts = time.monotonic()

        while not self._stop_event.is_set():
            loop_start = time.monotonic()

            if self._cap is None or not self._cap.isOpened():
                self._record_failure("VideoCapture 未打开")
                time.sleep(interval)
                continue

            try:
                ok, frame = self._cap.read()
            except Exception as exc:  # noqa: BLE001
                self._record_failure(f"read 异常: {exc}")
                time.sleep(interval)
                continue

            if not ok or frame is None:
                self._record_failure("read 返回 False / None")
                time.sleep(interval)
                continue

            # 成功取帧
            with self._lock:
                self._frame = frame
                self._frame_ts = time.monotonic()
            self._frame_event.set()

            # 状态更新
            self.status.consecutive_failures = 0
            self.status.total_frames += 1
            self.status.last_frame_at = datetime.now().isoformat()
            self.status.last_error = ""

            # 实际帧率统计（每 5s 重算一次）
            fps_counter_frames += 1
            elapsed = time.monotonic() - fps_counter_ts
            if elapsed >= 5.0:
                self.status.fps_actual = round(fps_counter_frames / elapsed, 2)
                fps_counter_frames = 0
                fps_counter_ts = time.monotonic()

            # 帧率控制：剩余时间 sleep
            spent = time.monotonic() - loop_start
            if spent < interval:
                time.sleep(interval - spent)

    def _record_failure(self, reason: str) -> None:
        """记录一次读帧失败，达到阈值则标记不可用。"""
        self.status.consecutive_failures += 1
        self.status.total_failures += 1
        self.status.last_error = reason
        if self.status.consecutive_failures >= self.fail_threshold:
            if self.status.available:
                logger.error(
                    "采集连续失败 %d 帧超过阈值 %d，标记为不可用: %s",
                    self.status.consecutive_failures,
                    self.fail_threshold,
                    reason,
                )
            self.status.available = False
        else:
            logger.debug("采集失败 %d/%d: %s", self.status.consecutive_failures, self.fail_threshold, reason)

    # ---------------- 主线程取帧 ----------------

    def read(self) -> Optional[np.ndarray]:
        """
        主线程调用：在 timeout_ms 内返回最新帧，超时返回 None。

        约束 §4.4：500ms 超时，禁止阻塞流水线。
        """
        if not self.status.available:
            return None

        deadline = time.monotonic() + self.timeout_ms / 1000.0

        # 如果已有较新的帧（< 1/fps 秒内），直接返回
        with self._lock:
            if self._frame is not None and (time.monotonic() - self._frame_ts) < (1.0 / self.target_fps):
                return self._frame.copy()

        # 等待新帧到达或超时
        self._frame_event.clear()
        remaining = deadline - time.monotonic()
        if remaining > 0 and self._frame_event.wait(timeout=remaining):
            with self._lock:
                if self._frame is not None:
                    return self._frame.copy()

        # 超时：返回最近一帧（如果有），否则 None
        with self._lock:
            if self._frame is not None:
                logger.debug("取帧超时，返回最近一帧")
                return self._frame.copy()
        return None

    def read_latest(self) -> Optional[np.ndarray]:
        """立即返回最新帧（不等待），无帧返回 None。"""
        with self._lock:
            if self._frame is not None:
                return self._frame.copy()
            return None


# ---------------------------------------------------------------------------
# 采集器工厂（按配置自动选择 RTSP / USB / mock）
# ---------------------------------------------------------------------------

class CaptureManager:
    """
    采集管理器：按配置选择 RTSP 主源，失败回退 USB，再失败回退 mock。
    约束 §4.4：连续 30 帧失败 → 标记不可用，Web 显示"视觉源异常"。
    """

    def __init__(self) -> None:
        self.camera: Optional[ThreadedCamera] = None
        self._mock_frame: Optional[np.ndarray] = None

    def start(self) -> bool:
        """按优先级尝试打开摄像头源。"""
        # 1. 主源（RTSP / 配置的 camera_source）
        src = settings.camera_source
        src_type = "rtsp"
        if src.startswith("/dev/video") or src.isdigit():
            src_type = "usb"

        self.camera = ThreadedCamera(
            source=src,
            source_type=src_type,
            target_fps=settings.capture_fps,
            timeout_ms=settings.capture_timeout_ms,
            fail_threshold=settings.capture_fail_threshold,
        )
        if self.camera.start():
            return True

        # 2. USB 回退
        if src_type != "usb":
            logger.info("主源失败，尝试 USB 回退: index=%d", settings.camera_fallback_usb)
            self.camera = ThreadedCamera(
                source=str(settings.camera_fallback_usb),
                source_type="usb",
                target_fps=settings.capture_fps,
                timeout_ms=settings.capture_timeout_ms,
                fail_threshold=settings.capture_fail_threshold,
            )
            if self.camera.start():
                return True

        # 3. mock 回退（生成测试图）
        logger.warning("所有摄像头源均不可用，启用 mock 模式")
        self._init_mock()
        return True

    def _init_mock(self) -> None:
        """生成 1280x720 的合成测试帧。"""
        self._mock_frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        # 画一些纹理便于测试
        cv2.putText(
            self._mock_frame,
            "MOCK CAMERA (no source available)",
            (60, 360),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.2,
            (0, 200, 255),
            2,
        )
        self.camera = None  # type: ignore[assignment]
        # 用一个假状态对象
        self._mock_status = CaptureStatus(
            available=True,
            source_type="mock",
            source_url="mock://localhost",
            started_at=datetime.now().isoformat(),
        )

    def read(self) -> Optional[np.ndarray]:
        """读取一帧。"""
        if self.camera is not None:
            return self.camera.read()
        if self._mock_frame is not None:
            return self._mock_frame.copy()
        return None

    def read_latest(self) -> Optional[np.ndarray]:
        if self.camera is not None:
            return self.camera.read_latest()
        if self._mock_frame is not None:
            return self._mock_frame.copy()
        return None

    def get_status(self) -> CaptureStatus:
        if self.camera is not None:
            return self.camera.status
        # mock 模式
        return getattr(self, "_mock_status", CaptureStatus(
            available=True, source_type="mock", source_url="mock://localhost"
        ))

    def stop(self) -> None:
        if self.camera is not None:
            self.camera.stop()
            self.camera = None


# ---------------------------------------------------------------------------
# 单例
# ---------------------------------------------------------------------------

capture_manager = CaptureManager()


# ---------------------------------------------------------------------------
# CLI 自测入口
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="M1 采集模块自测")
    parser.add_argument("--frames", type=int, default=30, help="读取帧数")
    parser.add_argument("--source", type=str, default=None, help="覆盖配置的摄像头源")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    if args.source:
        settings.camera_source = args.source

    if not capture_manager.start():
        print("[FAIL] 采集器启动失败")
        raise SystemExit(1)

    try:
        ok_count = 0
        for i in range(args.frames):
            frame = capture_manager.read()
            if frame is None:
                print(f"[{i+1}/{args.frames}] 取帧失败")
            else:
                ok_count += 1
                h, w = frame.shape[:2]
                print(f"[{i+1}/{args.frames}] OK  shape={w}x{h}")
        st = capture_manager.get_status()
        print("\n==== 采集状态 ====")
        print(f"  available         : {st.available}")
        print(f"  source_type       : {st.source_type}")
        print(f"  source_url        : {st.source_url}")
        print(f"  fps_actual        : {st.fps_actual}")
        print(f"  total_frames      : {st.total_frames}")
        print(f"  total_failures    : {st.total_failures}")
        print(f"  consecutive_fail  : {st.consecutive_failures}")
        print(f"  last_error        : {st.last_error}")
        print(f"  last_frame_at     : {st.last_frame_at}")
        print(f"\n成功取帧: {ok_count}/{args.frames}")
    finally:
        capture_manager.stop()
