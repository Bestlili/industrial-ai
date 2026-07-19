# Git 仓库与分支策略

> 对应 plan.md Day 1 任务 6：Git 仓库 + 分支策略 — main/develop 分支

## 仓库初始化

```bash
cd industrial_ai
git init
git add .
git commit -m "chore: Day1 项目脚手架（环境/DB/YOLO/Vue3/LangGraph）"
git branch -M main
git checkout -b develop
```

## 分支策略

采用简化的 Git Flow（8 人 × 1 周，轻量协作）：

| 分支 | 用途 | 保护 |
|:---|:---|:---|
| `main` | 生产可发布版本，对应 Jetson 上跑的代码 | 只接受 develop 的 PR，禁止直推 |
| `develop` | 集成分支，每日联调的基线 | 所有功能分支合入此分支 |
| `feature/<模块>-<任务>` | 功能分支，如 `feature/m1-capture`、`feature/m4-agent` | 完成后 PR 到 develop |
| `hotfix/<问题>` | 紧急修复，从 main 拉出，修完合回 main 和 develop | — |

## 分支命名约定

按 plan.md 模块前缀：
- `feature/m0-*` — 公共服务（DB/规则引擎/日志）
- `feature/m1-*` — 视觉质检
- `feature/m2-*` — 传感器采集
- `feature/m3-*` — 健康评估
- `feature/m4-*` — Agent
- `feature/m5-*` — 自动控制
- `feature/m6-*` — Web 前端/后端
- `feature/deploy-*` — systemd / kiosk

示例：
```
feature/m1-capture        # Day2 RTSP 拉流
feature/m1-inference      # Day2 YOLO 推理
feature/m4-agent          # Day3 LangGraph 状态图
feature/m6-frontend-dash  # Day4 仪表盘
```

## 提交信息规范

```
<type>(<模块>): <简要描述>

type: feat | fix | chore | docs | refactor | test | perf
模块: m0|m1|m2|m3|m4|m5|m6|deploy|docs
```

示例：
```
feat(m1): RTSP 拉流 + 500ms 超时 + 重试
fix(m5): 风扇控制幂等检查遗漏
chore(deploy): 新增 fastapi_web.service
docs(api): 校对 API 文档
```

## 协作流程（每日）

1. 早会确认当日任务分配 → 各人从 `develop` 拉功能分支
2. 开发中频繁小提交，自测通过后推送
3. 完成后发起 PR 到 `develop`，至少 1 人 review
4. Day 6 集成日：`develop` 联调通过后合并到 `main`，打 tag `v1.0.0-rc`
5. Day 7 验收通过后打 `v1.0.0`

## .gitignore 要点

- `.venv/` `node_modules/` `dist/` — 依赖与构建产物
- `models/*.engine` `models/*.pt` — 大模型文件（用脚本下载，不入库）
- `data/` `logs/` — 运行时数据
- `.env` — 环境变量（含密钥，禁止入库）
- `__pycache__/` `*.pyc` — Python 缓存
