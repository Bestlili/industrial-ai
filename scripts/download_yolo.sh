#!/bin/bash
# ============================================================================
# YOLO11n 模型获取与 TensorRT Engine 导出脚本
# 对应 plan.md Day 1 任务 3：YOLO11n 模型获取、COCO 预训练权重
# 在 Jetson 上执行：bash scripts/download_yolo.sh
# ============================================================================

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODELS_DIR="${PROJECT_ROOT}/models"
mkdir -p "${MODELS_DIR}"

echo "==== [1/3] 下载 YOLO11n COCO 预训练权重 ===="
# ultralytics 会在首次加载时自动下载 yolo11n.pt 到 cwd 或 models 目录
# 此处显式触发，确保权重就位
cd "${MODELS_DIR}"
if [ -f "yolo11n.pt" ]; then
    echo "[OK] yolo11n.pt 已存在，跳过下载"
else
    python - <<'PY'
from ultralytics import YOLO
# 下载 COCO 预训练权重（ultralytics 自动从官方源拉取）
model = YOLO("yolo11n.pt")
print("[OK] yolo11n.pt 下载完成:", model.model_name)
PY
fi

echo "==== [2/3] 导出 TensorRT Engine (FP16) ===="
# 规范 §1.3：TensorRT 8.6；约束 §1.3：推理用 TensorRT Engine，禁止 PyTorch/TF 推理
# 首次导出会较慢（数分钟），并生成 yolo11n.engine
if [ -f "yolo11n.engine" ]; then
    echo "[OK] yolo11n.engine 已存在，跳过导出"
else
    python - <<'PY'
from ultralytics import YOLO
model = YOLO("yolo11n.pt")
# Jetson Orin Nano 支持 FP16；imgsz=640 为 YOLO11 默认输入
model.export(
    format="engine",
    half=True,        # FP16 量化，提升 Jetson 推理速度
    imgsz=640,
    device=0,         # GPU
    simplify=True,
)
print("[OK] TensorRT Engine 导出完成: yolo11n.engine")
PY
fi

echo "==== [3/3] 验证推理 ===="
python - <<'PY'
import os
from ultralytics import YOLO

engine = "yolo11n.engine"
if os.path.exists(engine):
    model = YOLO(engine)
    print("[OK] TensorRT Engine 可加载")
else:
    print("[WARN] Engine 未生成，回退到 PT 验证")
    model = YOLO("yolo11n.pt")

# 用一张随机图验证前向推理不报错
import numpy as np
dummy = np.zeros((640, 640, 3), dtype=np.uint8)
res = model.predict(dummy, verbose=False)
print("[OK] 前向推理通过，输出形状:", res[0].boxes.data.shape if res[0].boxes is not None else "无检测")
PY

echo "==== 完成 ===="
echo "模型文件:"
ls -lh "${MODELS_DIR}"/yolo11n.*
echo ""
echo "注意: 首次导出 TensorRT Engine 会进行层融合与精度校准，耗时 3-10 分钟"
echo "风险应对 (plan.md §4): 若导出失败，备选 ONNX Runtime"
echo "  备选命令: python -c \"from ultralytics import YOLO; YOLO('yolo11n.pt').export(format='onnx', half=True)\""
