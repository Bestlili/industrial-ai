# industrial_ai

基于边缘AI与大模型智能体的工业质检与预测性维护系统。

## 目录结构

```
industrial_ai/
├── backend/                # FastAPI + SQLite + WebSocket + LangGraph
│   ├── config.py           # 全局配置（约束 §11.1）
│   ├── db.py               # SQLite 按日分表工具（Day1）
│   ├── api/                # REST 路由（Day5）
│   ├── modules/            # M0~M5 业务模块
│   │   ├── m4_agent.py     # LangGraph 状态机（Day1 脚手架）
│   │   └── m4_tools.py     # Agent 5 工具注册（Day1 脚手架）
│   └── websocket/          # WS 推送管理（Day2）
├── frontend/               # Vue3 + Vite + ECharts
│   └── src/
│       ├── api/            # REST 调用封装（约束 §11.2）
│       ├── composables/    # useWebSocket（约束 §11.2）
│       ├── components/     # Layout / Sidebar
│       ├── views/          # Login/Dashboard/History/Reports/Settings
│       └── router/         # 路由 + 守卫
├── systemd/                # 5 个 .service 文件（Day6）
├── models/                 # yolo11n.engine（脚本下载，不入库）
├── scripts/                # 环境搭建 / 依赖安装 / YOLO 导出
└── docs/                   # 环境搭建 / Git 分支策略
```

## 快速开始

### 后端（Jetson 上）

```bash
bash scripts/setup_env.sh        # 系统初始化
bash scripts/install_deps.sh     # Python 依赖
source .venv/bin/activate
python backend/db.py --init --seed-user   # 建表 + 默认用户
bash scripts/download_yolo.sh   # 下载 YOLO11n + 导出 TensorRT
```

### 前端

```bash
cd frontend
npm install
npm run dev      # http://localhost:8443
```

## 默认账号（开发期）

| 用户 | 密码 | 角色 |
|:---|:---|:---|
| admin | admin123 | admin |
| operator | operator123 | operator |
| viewer | viewer123 | viewer |

## 当前进度

- [x] Day1-T1 环境搭建脚本
- [x] Day1-T2 SQLite 初始化 + 按日分表
- [x] Day1-T3 YOLO11n 获取脚本
- [x] Day1-T4 Vue3 脚手架
- [x] Day1-T5 LangGraph 脚手架
- [x] Day1-T6 Git 分支策略
- [x] Day2-T1 M1 采集模块（RTSP/USB + 500ms 超时 + 30 帧失败 + 质量校验）
- [x] Day2-T2 M1 YOLO 推理 + NMS + 三段置信度过滤（≥0.5 fail / 0.3-0.5 low_conf / <0.3 丢弃）
- [x] Day2-T3 M2 传感器采集线程 + 合理性校验
- [x] Day2-T4 WebSocket 推送管理（detection/sensor 事件，后端 10fps）
- [x] Day2-T5 前端实时视频画面 + 检测框渲染 + 传感器看板
- [x] Day2-T6 最小 FastAPI WS 端点（/ws + /api/status）

## Day 2 联调启动

```bash
# 后端（Jetson 或开发机）
source .venv/bin/activate
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8080

# 前端
cd frontend
npm install
npm run dev      # http://localhost:8443 → 代理 /api /ws 到 8080
```

打开浏览器访问 http://localhost:8443，登录后进入 Dashboard：
- WebSocket 连接状态指示（WS●/WS○）
- 实时视频帧（detection 事件，2fps 节流）
- 传感器看板（sensor 事件，1s 更新）
- 检测状态徽章（PASS/FAIL/LOW_CONF）+ 推理耗时 + 模型后端
