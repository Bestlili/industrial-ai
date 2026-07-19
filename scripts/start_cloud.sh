#!/bin/bash
# 云端启动脚本 (电脑上执行)
# 边云协同架构 B - 云端

set -e

cd "$(dirname "$0")/.."

# 默认边缘端地址 (Jetson 局域网 IP)
export INDUSTRIAL_AI_CLOUD_EDGE_BASE_URL="${INDUSTRIAL_AI_CLOUD_EDGE_BASE_URL:-http://192.168.1.108:8080}"
export INDUSTRIAL_AI_CLOUD_EDGE_WS_URL="${INDUSTRIAL_AI_CLOUD_EDGE_WS_URL:-ws://192.168.1.108:8080/ws}"

# 云端端口
export INDUSTRIAL_AI_CLOUD_CLOUD_HOST="${INDUSTRIAL_AI_CLOUD_CLOUD_HOST:-0.0.0.0}"
export INDUSTRIAL_AI_CLOUD_CLOUD_PORT="${INDUSTRIAL_AI_CLOUD_CLOUD_PORT:-8081}"

# LLM (DeepSeek OpenAI 兼容协议)
export INDUSTRIAL_AI_CLOUD_LLM_MODEL="${INDUSTRIAL_AI_CLOUD_LLM_MODEL:-deepseek-chat}"
export INDUSTRIAL_AI_CLOUD_LLM_BASE_URL="${INDUSTRIAL_AI_CLOUD_LLM_BASE_URL:-https://api.deepseek.com/v1}"

# LLM API key —— 必须在环境变量或 .env 里设置
if [ -z "${INDUSTRIAL_AI_CLOUD_LLM_API_KEY:-}" ]; then
  echo "[警告] INDUSTRIAL_AI_CLOUD_LLM_API_KEY 未设置，将进入降级模式"
fi

echo "==== 启动云端 (电脑) ===="
echo "  WEB:        http://${INDUSTRIAL_AI_CLOUD_CLOUD_HOST}:${INDUSTRIAL_AI_CLOUD_CLOUD_PORT}"
echo "  EDGE_URL:   ${INDUSTRIAL_AI_CLOUD_EDGE_BASE_URL}"
echo "  LLM_MODEL:  ${INDUSTRIAL_AI_CLOUD_LLM_MODEL}"
echo "  LLM_URL:    ${INDUSTRIAL_AI_CLOUD_LLM_BASE_URL}"

exec uvicorn cloud.main:app \
  --host "${INDUSTRIAL_AI_CLOUD_CLOUD_HOST}" \
  --port "${INDUSTRIAL_AI_CLOUD_CLOUD_PORT}" \
  --log-level info
