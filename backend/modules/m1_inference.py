"""
M1 视觉质检 —— YOLO11n 推理 + NMS + 三段置信度过滤模块

对应 plan.md Day 2 任务 3、4：
  - YOLO11n TensorRT Engine 推理（FP16），ONNX/PT 回退
  - NMS 后处理
  - 三段置信度过滤（约束 §5）：
      confidence ≥ 0.5  → status="fail"     (确认缺陷)
      0.3 ≤ conf < 0.5  → status="low_conf" (Web 高亮，不建复核队列)
      confidence < 0.3  → 丢弃              (视为无缺陷)
  - 仅 fail 帧归档（约束 §8.2）

调用方向（约束 §3.2）：
  - M4 / M6 可调用本模块做推理
  - 本模块不得反向调用 M4 / M3
  - 本模块不得直接调用 M2
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 推理结果数据结构
# ---------------------------------------------------------------------------

@dataclass
class DetectionBox:
    """单个检测框。"""
    x1: int
    y1: int
    x2: int
    y2: int
    confidence: float
    cls_id: int
    cls_name: str


@dataclass
class InferenceResult:
    """单帧推理结果。"""
    image_id: str                       # 20260718_203001_001
    timestamp: str                      # ISO8601
    boxes: list[DetectionBox] = field(default_factory=list)
    # 按三段过滤分类（约束 §5）
    fail_boxes: list[DetectionBox] = field(default_factory=list)        # conf ≥ 0.5
    low_conf_boxes: list[DetectionBox] = field(default_factory=list)    # 0.3 ≤ conf < 0.5
    # 整体状态：fail / low_conf / pass
    status: str = "pass"                # "pass" | "fail" | "low_conf"
    max_confidence: float = 0.0
    inference_ms: float = 0.0
    model_backend: str = "unknown"      # "tensorrt" | "onnx" | "pt" | "mock"
    error: str = ""


# ---------------------------------------------------------------------------
# 模型后端抽象
# ---------------------------------------------------------------------------

class BaseModelBackend:
    """推理后端抽象基类。"""

    backend_name = "base"

    def __init__(self, model_path: str, defect_types: tuple[str, ...]) -> None:
        self.model_path = model_path
        self.defect_types = defect_types
        self.input_size: tuple[int, int] = (640, 640)  # W, H

    def warmup(self) -> None:
        """预热一次推理。"""
        dummy = np.zeros((self.input_size[1], self.input_size[0], 3), dtype=np.uint8)
        self.infer(dummy)

    def infer(self, image: np.ndarray) -> np.ndarray:
        """
        原始推理接口，返回 [N, 6] 数组：[x1, y1, x2, y2, conf, cls_id]（已做 NMS）。
        子类必须实现。
        """
        raise NotImplementedError


class MockBackend(BaseModelBackend):
    """无模型时的占位后端，返回空检测。"""

    backend_name = "mock"

    def infer(self, image: np.ndarray) -> np.ndarray:
        return np.zeros((0, 6), dtype=np.float32)


class TensorRTBackend(BaseModelBackend):
    """
    TensorRT FP16 推理后端（首选，约束 §1.3）。

    依赖：tensorrt, pycuda（Jetson 默认安装）
    输入：1x3x640x640 float16，归一化到 0-1，BGR→RGB，NCHW
    输出：原始检测张量，本类内做 NMS
    """

    backend_name = "tensorrt"

    def __init__(self, model_path: str, defect_types: tuple[str, ...]) -> None:
        super().__init__(model_path, defect_types)
        try:
            import tensorrt as trt  # type: ignore
            import pycuda.driver as cuda  # type: ignore
            import pycuda.autoinit  # noqa: F401  type: ignore
            self._trt = trt
            self._cuda = cuda
        except ImportError as exc:
            raise RuntimeError(f"TensorRT/pycuda 未安装: {exc}") from exc

        if not Path(model_path).exists():
            raise FileNotFoundError(f"TensorRT engine 不存在: {model_path}")

        self.logger = trt.Logger(trt.Logger.WARNING)
        runtime = trt.Runtime(self.logger)
        with open(model_path, "rb") as f:
            self.engine = runtime.deserialize_cuda_engine(f.read())
        if self.engine is None:
            raise RuntimeError(f"engine 反序列化失败: {model_path}")
        self.context = self.engine.create_execution_context()

        # 推断输入输出 shape
        self._input_name = None
        self._output_name = None
        for i in range(self.engine.num_io_tensors):
            name = self.engine.get_tensor_name(i)
            if self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT:
                self._input_name = name
            else:
                self._output_name = name

        # 分配 buffer
        self._input_shape = self.engine.get_tensor_shape(self._input_name)
        self._output_shape = self.engine.get_tensor_shape(self._output_name)
        self._input_host = cuda.pagelocked_empty(
            trt.volume(self._input_shape), dtype=np.float16
        )
        self._input_device = cuda.mem_alloc(self._input_host.nbytes)
        out_nbytes = int(trt.volume(self._output_shape)) * np.dtype(np.float32).itemsize
        self._output_host = cuda.pagelocked_empty(
            trt.volume(self._output_shape), dtype=np.float32
        )
        self._output_device = cuda.mem_alloc(out_nbytes)

        logger.info("TensorRT engine 已加载: %s input=%s output=%s",
                    model_path, self._input_shape, self._output_shape)

    def infer(self, image: np.ndarray) -> np.ndarray:
        """执行 TensorRT 推理 + NMS。"""
        # 预处理：letterbox + BGR→RGB + 归一化 + NCHW + FP16
        inp, ratio, (pad_w, pad_h) = _letterbox(image, self.input_size)
        inp = cv2.cvtColor(inp, cv2.COLOR_BGR2RGB)
        inp = inp.astype(np.float32) / 255.0
        inp = inp.transpose(2, 0, 1)[None]  # 1x3xHxW
        inp = np.ascontiguousarray(inp.astype(np.float16))

        # 拷贝到 device
        self._cuda.memcpy_htod(self._input_device, inp)
        self.context.execute_v2(
            [int(self._input_device), int(self._output_device)]
        )
        self._cuda.memcpy_dtoh(self._output_host, self._output_device)

        # 解析输出（YOLO11 输出格式：[1, 6, 8400] 或 [1, num, 6]）
        out = self._output_host.reshape(*self._output_shape)
        preds = _parse_yolo_output(out, self.input_size, ratio, pad_w, pad_h, image.shape[:2])
        return preds


class ONNXBackend(BaseModelBackend):
    """ONNX Runtime 推理后端（回退方案）。"""

    backend_name = "onnx"

    def __init__(self, model_path: str, defect_types: tuple[str, ...]) -> None:
        super().__init__(model_path, defect_types)
        try:
            import onnxruntime as ort  # type: ignore
        except ImportError as exc:
            raise RuntimeError(f"onnxruntime 未安装: {exc}") from exc
        if not Path(model_path).exists():
            raise FileNotFoundError(f"ONNX 模型不存在: {model_path}")

        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        self.session = ort.InferenceSession(model_path, providers=providers)
        self._input_name = self.session.get_inputs()[0].name
        out_meta = self.session.get_outputs()[0]
        self._output_shape = out_meta.shape
        logger.info("ONNX 模型已加载: %s providers=%s", model_path, self.session.get_providers())

    def infer(self, image: np.ndarray) -> np.ndarray:
        inp, ratio, (pad_w, pad_h) = _letterbox(image, self.input_size)
        inp = cv2.cvtColor(inp, cv2.COLOR_BGR2RGB)
        inp = inp.astype(np.float32) / 255.0
        inp = inp.transpose(2, 0, 1)[None]
        inp = np.ascontiguousarray(inp)

        out = self.session.run(None, {self._input_name: inp})[0]
        preds = _parse_yolo_output(out, self.input_size, ratio, pad_w, pad_h, image.shape[:2])
        return preds


class PTBackend(BaseModelBackend):
    """Ultralytics YOLO11n .pt 权重推理后端（最后回退）。"""

    backend_name = "pt"

    def __init__(self, model_path: str, defect_types: tuple[str, ...]) -> None:
        super().__init__(model_path, defect_types)
        try:
            from ultralytics import YOLO  # type: ignore
        except ImportError as exc:
            raise RuntimeError(f"ultralytics 未安装: {exc}") from exc
        if not Path(model_path).exists():
            raise FileNotFoundError(f"PT 权重不存在: {model_path}")
        self.model = YOLO(model_path)
        logger.info("PT 模型已加载: %s", model_path)

    def infer(self, image: np.ndarray) -> np.ndarray:
        results = self.model(image, verbose=False)
        preds = []
        for r in results:
            for b in r.boxes:
                x1, y1, x2, y2 = b.xyxy[0].cpu().numpy().tolist()
                preds.append([x1, y1, x2, y2, float(b.conf[0]), int(b.cls[0])])
        return np.array(preds, dtype=np.float32).reshape(-1, 6)


# ---------------------------------------------------------------------------
# 预处理 / 后处理工具
# ---------------------------------------------------------------------------

def _letterbox(image: np.ndarray, target_size: tuple[int, int]) -> tuple[np.ndarray, float, tuple[int, int]]:
    """
    保持比例缩放并 pad 到 target_size。返回 (image, ratio, (pad_w, pad_h))。
    """
    h, w = image.shape[:2]
    tw, th = target_size
    ratio = min(tw / w, th / h)
    new_w, new_h = int(w * ratio), int(h * ratio)
    resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    pad_w = (tw - new_w) // 2
    pad_h = (th - new_h) // 2
    out = np.full((th, tw, 3), 114, dtype=np.uint8)
    out[pad_h:pad_h + new_h, pad_w:pad_w + new_w] = resized
    return out, ratio, (pad_w, pad_h)


def _parse_yolo_output(
    out: np.ndarray,
    input_size: tuple[int, int],
    ratio: float,
    pad_w: int,
    pad_h: int,
    orig_shape: tuple[int, int],
) -> np.ndarray:
    """
    解析 YOLO11 原始输出，做 NMS，还原到原图坐标。
    返回 [N, 6]：[x1, y1, x2, y2, conf, cls_id]。
    """
    # YOLO11 输出常见两种形状：
    #   (1, 6, 8400)  —— 转置为 (1, 8400, 6)
    #   (1, N, 6)    —— 直接用
    if out.ndim == 3 and out.shape[1] == 6 and out.shape[2] > 6:
        out = out[0].T  # (8400, 6)
    elif out.ndim == 3:
        out = out[0]
    elif out.ndim == 2:
        pass
    else:
        return np.zeros((0, 6), dtype=np.float32)

    if out.shape[0] == 0:
        return np.zeros((0, 6), dtype=np.float32)

    # 期望列：[cx, cy, w, h, conf, cls_id] 或 [x1,y1,x2,y2,...]
    # 这里按 ultralytics 默认 [cx, cy, w, h, conf, cls_id] 处理
    if out.shape[1] >= 6:
        cx, cy, bw, bh = out[:, 0], out[:, 1], out[:, 2], out[:, 3]
        conf = out[:, 4]
        cls_id = out[:, 5]
    else:
        return np.zeros((0, 6), dtype=np.float32)

    # 还原到 letterbox 坐标
    x1 = cx - bw / 2.0
    y1 = cy - bh / 2.0
    x2 = cx + bw / 2.0
    y2 = cy + bh / 2.0

    # 减 pad，除 ratio → 原图坐标
    x1 = (x1 - pad_w) / ratio
    y1 = (y1 - pad_h) / ratio
    x2 = (x2 - pad_w) / ratio
    y2 = (y2 - pad_h) / ratio

    orig_h, orig_w = orig_shape
    x1 = np.clip(x1, 0, orig_w - 1)
    y1 = np.clip(y1, 0, orig_h - 1)
    x2 = np.clip(x2, 0, orig_w - 1)
    y2 = np.clip(y2, 0, orig_h - 1)

    # NMS（按类别）
    keep = _nms_per_class(x1, y1, x2, y2, conf, cls_id, iou_threshold=0.45)
    if len(keep) == 0:
        return np.zeros((0, 6), dtype=np.float32)

    preds = np.stack([
        x1[keep], y1[keep], x2[keep], y2[keep], conf[keep], cls_id[keep]
    ], axis=1).astype(np.float32)
    return preds


def _nms_per_class(
    x1: np.ndarray, y1: np.ndarray, x2: np.ndarray, y2: np.ndarray,
    conf: np.ndarray, cls_id: np.ndarray, iou_threshold: float = 0.45,
) -> list[int]:
    """按类别做 NMS，返回保留的索引列表。"""
    keep: list[int] = []
    for c in np.unique(cls_id):
        idx = np.where(cls_id == c)[0]
        if len(idx) == 0:
            continue
        order = conf[idx].argsort()[::-1]
        idx = idx[order]
        cx1, cy1, cx2, cy2, cconf = x1[idx], y1[idx], x2[idx], y2[idx], conf[idx]
        areas = (cx2 - cx1) * (cy2 - cy1)
        order_list = list(range(len(idx)))
        while order_list:
            i = order_list.pop(0)
            keep.append(int(idx[i]))
            if not order_list:
                break
            xx1 = np.maximum(cx1[i], cx1[order_list])
            yy1 = np.maximum(cy1[i], cy1[order_list])
            xx2 = np.minimum(cx2[i], cx2[order_list])
            yy2 = np.minimum(cy2[i], cy2[order_list])
            inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
            iou = inter / (areas[i] + areas[order_list] - inter + 1e-9)
            order_list = [j for k, j in enumerate(order_list) if iou[k] < iou_threshold]
    return keep


# ---------------------------------------------------------------------------
# 推理引擎
# ---------------------------------------------------------------------------

class InferenceEngine:
    """
    YOLO11n 推理引擎，按优先级选择后端：
      1. TensorRT FP16 engine（约束 §1.3 首选）
      2. ONNX（Jetson 上 CUDA EP）
      3. PT 权重（ultralytics 原生）
      4. mock（无模型时占位）

    对外提供 infer_with_filter()：返回三段过滤后的 InferenceResult。
    """

    def __init__(self) -> None:
        self.backend: BaseModelBackend = MockBackend(
            "mock://localhost", settings.defect_types
        )
        self.backend_name = "mock"

    def load(self) -> bool:
        """按优先级加载模型。成功返回 True。"""
        # 1. TensorRT
        trt_path = settings.yolo_model_path
        if trt_path and Path(trt_path).exists() and trt_path.endswith(".engine"):
            try:
                self.backend = TensorRTBackend(trt_path, settings.defect_types)
                self.backend_name = self.backend.backend_name
                logger.info("已加载 TensorRT 后端: %s", trt_path)
                self.backend.warmup()
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("TensorRT 后端加载失败，尝试回退: %s", exc)

        # 2. ONNX
        onnx_path = trt_path.replace(".engine", ".onnx")
        if Path(onnx_path).exists():
            try:
                self.backend = ONNXBackend(onnx_path, settings.defect_types)
                self.backend_name = self.backend.backend_name
                logger.info("已加载 ONNX 后端: %s", onnx_path)
                self.backend.warmup()
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("ONNX 后端加载失败，尝试 PT 回退: %s", exc)

        # 3. PT
        pt_path = settings.yolo_model_fallback
        if pt_path and Path(pt_path).exists() and pt_path.endswith(".pt"):
            try:
                self.backend = PTBackend(pt_path, settings.defect_types)
                self.backend_name = self.backend.backend_name
                logger.info("已加载 PT 后端: %s", pt_path)
                self.backend.warmup()
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("PT 后端加载失败，使用 mock: %s", exc)

        # 4. mock
        logger.warning("无可用模型，推理引擎使用 mock 后端（返回空检测）")
        self.backend = MockBackend("mock://localhost", settings.defect_types)
        self.backend_name = "mock"
        return False

    def infer_raw(self, image: np.ndarray) -> np.ndarray:
        """原始推理，返回 [N, 6]。"""
        return self.backend.infer(image)

    def infer_with_filter(self, image: np.ndarray) -> InferenceResult:
        """
        推理 + 三段置信度过滤（约束 §5）。

        confidence ≥ 0.5  → fail
        0.3 ≤ conf < 0.5  → low_conf
        confidence < 0.3  → 丢弃
        """
        image_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:3]
        timestamp = datetime.now().isoformat()

        t0 = time.monotonic()
        try:
            preds = self.backend.infer(image)
            inference_ms = (time.monotonic() - t0) * 1000.0
        except Exception as exc:  # noqa: BLE001
            logger.exception("推理异常")
            return InferenceResult(
                image_id=image_id, timestamp=timestamp,
                status="pass", inference_ms=0.0,
                model_backend=self.backend_name, error=str(exc),
            )

        # 构造 DetectionBox 列表
        boxes: list[DetectionBox] = []
        for row in preds:
            x1, y1, x2, y2, conf, cls_id = row.tolist()
            cls_id = int(cls_id)
            cls_name = (
                settings.defect_types[cls_id]
                if 0 <= cls_id < len(settings.defect_types)
                else f"cls_{cls_id}"
            )
            boxes.append(DetectionBox(
                x1=int(x1), y1=int(y1), x2=int(x2), y2=int(y2),
                confidence=float(conf), cls_id=cls_id, cls_name=cls_name,
            ))

        # 三段过滤（约束 §5）
        conf_high = settings.conf_high  # 0.5
        conf_low = settings.conf_low    # 0.3

        fail_boxes = [b for b in boxes if b.confidence >= conf_high]
        low_conf_boxes = [b for b in boxes if conf_low <= b.confidence < conf_high]
        # conf < conf_low 的丢弃

        # 整体状态
        if fail_boxes:
            status = "fail"
        elif low_conf_boxes:
            status = "low_conf"
        else:
            status = "pass"

        max_conf = max((b.confidence for b in boxes), default=0.0)

        return InferenceResult(
            image_id=image_id,
            timestamp=timestamp,
            boxes=boxes,
            fail_boxes=fail_boxes,
            low_conf_boxes=low_conf_boxes,
            status=status,
            max_confidence=max_conf,
            inference_ms=inference_ms,
            model_backend=self.backend_name,
        )

    def draw_boxes(self, image: np.ndarray, result: InferenceResult) -> np.ndarray:
        """在图像上绘制检测框（fail 红、low_conf 黄），供前端预览。"""
        out = image.copy()
        for b in result.fail_boxes:
            cv2.rectangle(out, (b.x1, b.y1), (b.x2, b.y2), (0, 0, 255), 2)
            label = f"{b.cls_name} {b.confidence:.2f}"
            cv2.putText(out, label, (b.x1, max(b.y1 - 6, 12)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
        for b in result.low_conf_boxes:
            cv2.rectangle(out, (b.x1, b.y1), (b.x2, b.y2), (0, 200, 255), 1)
            label = f"{b.cls_name} {b.confidence:.2f}"
            cv2.putText(out, label, (b.x1, max(b.y1 - 6, 12)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 255), 1)
        return out


# ---------------------------------------------------------------------------
# 归档（仅 fail 帧，约束 §8.2）
# ---------------------------------------------------------------------------

def archive_fail_image(image: np.ndarray, result: InferenceResult) -> Optional[str]:
    """
    仅对 status=fail 的帧归档，JPEG 质量 85（约束 §8.2）。
    返回归档路径，非 fail 返回 None。
    """
    if result.status != "fail":
        return None

    archive_dir = Path(settings.image_archive_dir)
    archive_dir.mkdir(parents=True, exist_ok=True)
    # 按日子目录
    day = datetime.now().strftime("%Y%m%d")
    day_dir = archive_dir / day
    day_dir.mkdir(parents=True, exist_ok=True)

    filename = f"{result.image_id}_{result.status}.jpg"
    path = day_dir / filename
    cv2.imwrite(str(path), image, [int(cv2.IMWRITE_JPEG_QUALITY), settings.image_quality])
    return str(path)


# ---------------------------------------------------------------------------
# 单例
# ---------------------------------------------------------------------------

inference_engine = InferenceEngine()


# ---------------------------------------------------------------------------
# CLI 自测
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    from m1_capture import capture_manager  # noqa: E402
    from m1_quality_check import read_with_quality_check  # noqa: E402

    parser = argparse.ArgumentParser(description="M1 推理模块自测")
    parser.add_argument("--frames", type=int, default=5)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    inference_engine.load()
    print(f"模型后端: {inference_engine.backend_name}")

    capture_manager.start()
    try:
        for i in range(args.frames):
            frame, qr = read_with_quality_check(capture_manager)
            if frame is None or not qr.ok:
                print(f"[{i+1}/{args.frames}] 取帧失败: {qr.reason}")
                continue
            result = inference_engine.infer_with_filter(frame)
            print(
                f"[{i+1}/{args.frames}] status={result.status} "
                f"fail={len(result.fail_boxes)} low_conf={len(result.low_conf_boxes)} "
                f"max_conf={result.max_confidence:.3f} "
                f"inf={result.inference_ms:.1f}ms backend={result.model_backend}"
            )
    finally:
        capture_manager.stop()
