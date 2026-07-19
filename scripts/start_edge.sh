#!/bin/bash
# 边缘端启动脚本 (Jetson 上执行)
# 边云协同架构 B - 边缘端

set -e

cd "$(dirname "$0")/.."

# 默认 mock 模式（无硬件时）；有硬件时在 .env 里覆盖
export INDUSTRIAL_AI_SENSOR_MOCK="${INDUSTRIAL_AI_SENSOR_MOCK:-true}"
export INDUSTRIAL_AI_CONTROL_MOCK="${INDUSTRIAL_AI_CONTROL_MOCK:-true}"

# 端口
export INDUSTRIAL_AI_WEB_HOST="${INDUSTRIAL_AI_WEB_HOST:-0.0.0.0}"
export INDUSTRIAL_AI_WEB_PORT="${INDUSTRIAL_AI_WEB_PORT:-8080}"

echo "==== 启动边缘端 (Jetson) ===="
echo "  WEB:  http://${INDUSTRIAL_AI_WEB_HOST}:${INDUSTRIAL_AI_WEB_PORT}"
echo "  SENSOR_MOCK: ${INDUSTRIAL_AI_SENSOR_MOCK}"
echo "  CONTROL_MOCK: ${INDUSTRIAL_AI_CONTROL_MOCK}"

exec uvicorn backend.main:app \
  --host "${INDUSTRIAL_AI_WEB_HOST}" \
  --port "${INDUSTRIAL_AI_WEB_PORT}" \
  --log-level info
