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
