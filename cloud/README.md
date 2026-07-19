# 云端服务 (cloud/)

边云协同架构 B 的云端部分，跑在电脑上。

## 职责

- **LLM Agent (M4)**：LangGraph 状态机 + DeepSeek 云 API 问答（OpenAI 兼容协议）
- **降级模式**：LLM 不可达时关键词匹配 + 模板回复
- **报告生成**：调 LLM 生成日报/周报
- **前端托管**：挂载 `frontend/dist` 静态资源
- **边缘端透传**：转发边缘端 REST API（前端可统一走云端）

## 不做的事

- 不直接 import `backend.*` 模块
- 不直接访问硬件（GPIO/I2C/摄像头）
- 不做实时推理（YOLO 在边缘端）

## 启动

```bash
# 从项目根目录
INDUSTRIAL_AI_CLOUD_LLM_API_KEY=sk-xxx \
uvicorn cloud.main:app --host 0.0.0.0 --port 8081
```

或用脚本：
```bash
bash scripts/start_cloud.sh
```

## 配置

通过环境变量（前缀 `INDUSTRIAL_AI_CLOUD_`）或项目根 `.env`：

| 变量 | 默认 | 说明 |
|:---|:---|:---|
| `CLOUD_HOST` | 0.0.0.0 | 监听地址 |
| `CLOUD_PORT` | 8081 | 云端端口 |
| `EDGE_BASE_URL` | http://192.168.1.108:8080 | 边缘端 Jetson 地址 |
| `EDGE_WS_URL` | ws://192.168.1.108:8080/ws | 边缘端 WS 地址 |
| `EDGE_TIMEOUT_S` | 3.0 | 调边缘端超时 |
| `LLM_API_KEY` | (空) | DeepSeek API key (sk-xxx)，空则降级 |
| `LLM_MODEL` | deepseek-chat | DeepSeek 模型名（deepseek-chat / deepseek-reasoner） |
| `LLM_BASE_URL` | https://api.deepseek.com/v1 | OpenAI 兼容端点 |
| `LLM_TIMEOUT_S` | 5 | LLM 超时进降级 |
| `JWT_SECRET` | dev_only... | 与边缘端共享 |

## API

| 方法 | 路径 | 说明 |
|:---|:---|:---|
| GET | /api/health | 云端健康 |
| POST | /api/agent/chat | Agent 问答 |
| GET | /api/agent/traces | 决策链 trace |
| POST | /api/report/generate | 生成报告 |
| GET | /api/edge/status | 透传边缘端状态 |
| GET | /api/edge/sensor | 透传边缘端传感器 |
| GET | /api/edge/detection | 透传边缘端检测 |
| GET | /api/edge/health | 透传边缘端健康评分 |
| POST | /api/control/fan | 转发风扇控制到边缘端 |

## 依赖

只装云端需要的：
```bash
pip install fastapi uvicorn httpx langgraph langchain openai pydantic-settings
```
