import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

// 对应 plan.md Day 1 任务 4：Vue3 + Vite 项目脚手架
// 约束 §11.2：Vue3 <script setup>；API 调用放 src/api/；WebSocket 放 src/composables/
//
// 边云协同架构 B：
//   - 边缘端 (Jetson)  : http://192.168.1.108:8080  (检测/传感器/状态/控制/WS)
//   - 云端   (电脑)    : http://localhost:8081      (Agent/报告/认证)
// 通过 .env.development 的 VITE_EDGE_HOST / VITE_CLOUD_HOST 配置；
// 未配置时回退到 vite 代理（同机调试 localhost:8080）。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const edgeTarget = env.VITE_EDGE_PROXY || 'http://localhost:8080'
  const cloudTarget = env.VITE_CLOUD_PROXY || 'http://localhost:8081'

  return {
    plugins: [vue()],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    server: {
      host: '0.0.0.0',
      port: 8443,
      // 开发期代理：当未设置 VITE_EDGE_HOST/VITE_CLOUD_HOST 时，前端走相对路径 /api/...，
      // 由 vite 代理转发到对应后端。设了环境变量后前端直连，不走代理。
      proxy: {
        // 云端路由（优先匹配，避免被 /api 通用规则吞掉）
        '/api/agent': { target: cloudTarget, changeOrigin: true },
        '/api/report': { target: cloudTarget, changeOrigin: true },
        '/api/login': { target: cloudTarget, changeOrigin: true },
        // 边缘端通用 /api + /ws
        '/api': { target: edgeTarget, changeOrigin: true },
        '/ws': { target: edgeTarget.replace(/^http/, 'ws'), ws: true },
      },
    },
    build: {
      outDir: 'dist',
      target: 'es2020',
      chunkSizeWarningLimit: 1500,
    },
  }
})
