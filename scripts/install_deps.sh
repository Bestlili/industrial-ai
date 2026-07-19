#!/bin/bash
# ============================================================================
# Python 环境与依赖安装脚本
# 对应 plan.md Day 1 任务 1
# 在 Jetson 上执行：bash scripts/install_deps.sh
# ============================================================================

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV_DIR="${PROJECT_ROOT}/.venv"

echo "==== [1/4] 创建 Python 虚拟环境 ===="
python3.10 -m venv "${VENV_DIR}"
source "${VENV_DIR}/bin/activate"

echo "==== [2/4] 升级 pip ===="
pip install --upgrade pip setuptools wheel

echo "==== [3/4] 安装 Python 依赖 ===="
# 先装 numpy（Jetson 上需用系统 OpenCV 对应版本，避免 ABI 冲突）
pip install "numpy>=1.26,<2.0"

# 安装项目依赖
pip install -r "${PROJECT_ROOT}/requirements.txt"

echo "==== [4/4] 验证关键依赖 ===="
python - <<'PY'
import sys
checks = [
    ("fastapi", "FastAPI"),
    ("uvicorn", "uvicorn"),
    ("jwt", "PyJWT"),
    ("bcrypt", "bcrypt"),
    ("ultralytics", "YOLO11n"),
    ("cv2", "OpenCV"),
    ("langgraph", "LangGraph"),
    ("langchain", "LangChain"),
    ("openai", "DeepSeek OpenAI 兼容 SDK"),
    ("psutil", "psutil"),
    ("smbus2", "smbus2"),
]
ok = True
for mod, name in checks:
    try:
        __import__(mod)
        print(f"  [OK] {name}")
    except ImportError as e:
        print(f"  [FAIL] {name}: {e}")
        ok = False
print("Python:", sys.version)
sys.exit(0 if ok else 1)
PY

echo "==== 完成 ===="
echo "激活环境: source ${VENV_DIR}/bin/activate"
