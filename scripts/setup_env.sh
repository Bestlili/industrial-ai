#!/bin/bash
# ============================================================================
# Jetson Orin Nano 系统初始化脚本
# 对应 plan.md Day 1 任务 1：Jetson 系统初始化、Python 环境、依赖安装
# 在 Jetson 上以普通用户执行：bash scripts/setup_env.sh
# ============================================================================

set -euo pipefail

echo "==== [1/6] 系统环境检查 ===="
# 检查 JetPack / CUDA / TensorRT 版本（参考《硬件接入操作指南》）
if ! command -v nvcc &>/dev/null; then
    echo "[WARN] nvcc 未找到，CUDA 可能未安装或未加入 PATH"
else
    echo "[OK] CUDA: $(nvcc --version | grep release)"
fi

if ! ldconfig -p | grep -q libnvinfer; then
    echo "[ERROR] TensorRT 未安装，请先安装 TensorRT 8.6+"
    exit 1
else
    echo "[OK] TensorRT: $(dpkg -l | grep -i tensorrt | head -1 | awk '{print $2,$3}')"
fi

echo "==== [2/6] 系统依赖安装 ===="
sudo apt-get update -qq
sudo apt-get install -y -qq \
    python3.10 python3.10-venv python3-pip \
    libopenblas-dev liblapack-dev gfortran \
    libjpeg-dev libpng-dev \
    i2c-tools python3-smbus \
    jetson-gpio \
    chromium-browser \
    systemd

echo "==== [3/6] 创建工作目录 ===="
# 数据/日志/模型/图像缓存目录（规范 §1.1 部署拓扑）
sudo mkdir -p /etc/industrial_ai
sudo mkdir -p /var/lib/industrial_ai/sqlite
sudo mkdir -p /var/lib/industrial_ai/images
sudo mkdir -p /var/lib/industrial_ai/reports
sudo mkdir -p /var/log/industrial_ai

# 当前用户赋权（假设开发用户为 $USER）
sudo chown -R "$USER":"$USER" /var/lib/industrial_ai /var/log/industrial_ai /etc/industrial_ai

echo "==== [4/6] 配置 GPIO 权限 ===="
# Jetson.GPIO 要求用户在 gpio 组中
sudo usermod -aG gpio "$USER"
echo "[INFO] 已将 $USER 加入 gpio 组，需重新登录生效"

echo "==== [5/6] 生成密钥文件 ===="
# JWT 密钥（规范 §7.1：/etc/industrial_ai/secrets.conf 权限 600）
if [ ! -f /etc/industrial_ai/secrets.conf ]; then
    JWT_SECRET=$(openssl rand -hex 32)
    echo "JWT_SECRET=${JWT_SECRET}" | sudo tee /etc/industrial_ai/secrets.conf > /dev/null
    sudo chmod 600 /etc/industrial_ai/secrets.conf
    sudo chown root:root /etc/industrial_ai/secrets.conf
    echo "[OK] JWT 密钥已生成 (/etc/industrial_ai/secrets.conf)"
else
    echo "[OK] JWT 密钥已存在，跳过"
fi

echo "==== [6/6] 完成 ===="
echo "下一步: bash scripts/install_deps.sh"
echo "注意: 重新登录以使 gpio 组生效"
