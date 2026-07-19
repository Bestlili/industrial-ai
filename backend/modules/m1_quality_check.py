"""
M1 视觉质检 —— 图像质量校验模块

对应 plan.md Day 2 任务 2：
  - 图像质量校验 + 500ms 超时 + 重试
  - 在采集失败时触发重试，避免单帧抖动误判

约束 §4.4：禁止采集阻塞导致整条流水线卡死
约束 §5：仅对通过质量校验的帧做推理，避免噪声误报
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

from config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 质量校验结果
# ---------------------------------------------------------------------------

@dataclass
class QualityResult:
    """单帧质量校验结果。"""
    ok: bool                       # 是否通过
    reason: str = ""               # 失败原因
    brightness: float = 0.0        # 平均亮度 0-255
    contrast: float = 0.0          # 标准差
    sharpness: float = 0.0         # 拉普拉斯方差（清晰度）
    is_blank: bool = False         # 是否为全黑/全白
    elapsed_ms: float = 0.0


# 质量阈值（可被 admin 在 Web 端覆盖，约束 §5）
_MIN_BRIGHTNESS = 15.0    # 低于此值视为过暗
_MAX_BRIGHTNESS = 240.0   # 高于此值视为过曝
_MIN_CONTRAST = 10.0      # 标准差低于此值视为平淡/全色
_MIN_SHARPNESS = 50.0     # 拉普拉斯方差低于此值视为模糊


# ---------------------------------------------------------------------------
# 校验函数
# ---------------------------------------------------------------------------

def check_quality(frame: np.ndarray) -> QualityResult:
    """
    对单帧做质量校验。耗时通常 < 5ms（720p）。

    校验项：
      1. 非空、尺寸合法
      2. 非全黑/全白（blank）
      3. 亮度在合理区间
      4. 对比度足够
      5. 清晰度（拉普拉斯方差）足够
    """
    t0 = time.monotonic()

    if frame is None:
        return QualityResult(ok=False, reason="frame is None", elapsed_ms=0.0)

    if frame.ndim != 3 or frame.shape[2] != 3:
        return QualityResult(ok=False, reason=f"shape 异常: {frame.shape}", elapsed_ms=0.0)

    h, w = frame.shape[:2]
    if h < 64 or w < 64:
        return QualityResult(ok=False, reason=f"尺寸过小: {w}x{h}", elapsed_ms=0.0)

    # 转灰度（单次）
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    # 亮度
    brightness = float(gray.mean())
    # 对比度（标准差）
    contrast = float(gray.std())
    # 清晰度（Laplacian 方差）
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())

    elapsed_ms = (time.monotonic() - t0) * 1000.0

    # 判定
    is_blank = brightness < _MIN_BRIGHTNESS or brightness > _MAX_BRIGHTNESS
    if is_blank:
        return QualityResult(
            ok=False,
            reason=f"blank frame (brightness={brightness:.1f})",
            brightness=brightness,
            contrast=contrast,
            sharpness=sharpness,
            is_blank=True,
            elapsed_ms=elapsed_ms,
        )
    if contrast < _MIN_CONTRAST:
        return QualityResult(
            ok=False,
            reason=f"low contrast ({contrast:.1f} < {_MIN_CONTRAST})",
            brightness=brightness,
            contrast=contrast,
            sharpness=sharpness,
            elapsed_ms=elapsed_ms,
        )
    if sharpness < _MIN_SHARPNESS:
        return QualityResult(
            ok=False,
            reason=f"blurry (sharpness={sharpness:.1f} < {_MIN_SHARPNESS})",
            brightness=brightness,
            contrast=contrast,
            sharpness=sharpness,
            elapsed_ms=elapsed_ms,
        )

    return QualityResult(
        ok=True,
        brightness=brightness,
        contrast=contrast,
        sharpness=sharpness,
        elapsed_ms=elapsed_ms,
    )


# ---------------------------------------------------------------------------
# 带超时 + 重试的取帧 + 校验
# ---------------------------------------------------------------------------

def read_with_quality_check(
    capture_manager,
    timeout_ms: Optional[int] = None,
    max_retries: Optional[int] = None,
) -> tuple[Optional[np.ndarray], QualityResult]:
    """
    从采集管理器读帧并做质量校验，失败则重试。

    约束 §4.4：500ms 超时 + 重试，禁止阻塞流水线。
    约束 §5：仅通过质量校验的帧才送推理。

    Returns:
        (frame, result) —— frame 为 None 表示最终未取到合格帧
    """
    timeout_ms = settings.capture_timeout_ms if timeout_ms is None else int(timeout_ms)
    max_retries = settings.capture_max_retries if max_retries is None else int(max_retries)

    last_result = QualityResult(ok=False, reason="未执行")
    last_frame: Optional[np.ndarray] = None

    deadline = time.monotonic() + (timeout_ms / 1000.0) * (max_retries + 1)

    for attempt in range(max_retries + 1):
        if time.monotonic() > deadline:
            last_result = QualityResult(ok=False, reason="整体超时")
            return None, last_result

        frame = capture_manager.read()
        if frame is None:
            last_result = QualityResult(ok=False, reason=f"read 返回 None (attempt {attempt+1})")
            logger.debug("取帧失败 attempt=%d/%d", attempt + 1, max_retries + 1)
            continue

        result = check_quality(frame)
        last_result = result
        last_frame = frame

        if result.ok:
            return frame, result

        logger.debug(
            "质量校验失败 attempt=%d/%d reason=%s bright=%.1f contrast=%.1f sharp=%.1f",
            attempt + 1, max_retries + 1, result.reason, result.brightness, result.contrast, result.sharpness,
        )

    return last_frame, last_result


# ---------------------------------------------------------------------------
# CLI 自测
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    from m1_capture import capture_manager  # noqa: E402

    parser = argparse.ArgumentParser(description="M1 质量校验自测")
    parser.add_argument("--frames", type=int, default=10)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    capture_manager.start()
    try:
        ok_count = 0
        for i in range(args.frames):
            frame, result = read_with_quality_check(capture_manager)
            tag = "OK" if result.ok else "FAIL"
            print(f"[{i+1}/{args.frames}] {tag}  reason={result.reason}  "
                  f"bright={result.brightness:.1f} contrast={result.contrast:.1f} "
                  f"sharp={result.sharpness:.1f}  elapsed={result.elapsed_ms:.1f}ms")
            if result.ok:
                ok_count += 1
        print(f"\n合格帧: {ok_count}/{args.frames}")
    finally:
        capture_manager.stop()
