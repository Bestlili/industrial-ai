"""
云端服务包 (边云协同架构 B)

跑在电脑上，负责：
  - LLM Agent (Qwen-Max) 问答与报告生成
  - 前端静态资源托管
  - 通过局域网调用边缘端 (Jetson) 的 REST API 拿数据

不直接 import backend.* 模块，跨边界只走 HTTP/WS。
"""
