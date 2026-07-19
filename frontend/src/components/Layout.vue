<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import Sidebar from './Sidebar.vue'

const router = useRouter()
const route = useRoute()

const collapsed = ref(false)
const degraded = ref(false)
const alertCount = ref(2)
const showAlert = ref(false)
const alertMsg = ref('')
const currentTime = ref(new Date().toLocaleTimeString('zh-CN', { hour12: false }))

let clockTimer: number | null = null
let alertTimer: number | null = null

function toggleDegraded() {
  degraded.value = !degraded.value
}

function logout() {
  localStorage.clear()
  router.push('/login')
}

onMounted(() => {
  if (!localStorage.getItem('token')) {
    router.push('/login')
  }
  clockTimer = window.setInterval(() => {
    currentTime.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  }, 1000)
  // 模拟偶发告警（Day1 脚手架占位，Day5 接 WebSocket alarm 事件）
  alertTimer = window.setTimeout(() => {
    alertMsg.value = '⚠ 检测到高温异常：主轴温度 78.3°C 超过阈值 75°C'
    showAlert.value = true
    window.setTimeout(() => (showAlert.value = false), 5000)
  }, 8000)
})

onUnmounted(() => {
  if (clockTimer) clearInterval(clockTimer)
  if (alertTimer) clearTimeout(alertTimer)
})
</script>

<template>
  <div class="flex h-screen overflow-hidden" style="background: var(--background)">
    <Sidebar :collapsed="collapsed" :alert-count="alertCount" @toggle="collapsed = !collapsed" />

    <div class="flex-1 flex flex-col min-w-0 overflow-hidden">
      <!-- 顶栏 -->
      <header
        class="flex-shrink-0 flex items-center px-4 gap-3"
        style="height: 44px; border-bottom: 1px solid rgba(0,200,248,0.08); background: rgba(8,15,29,0.9); backdrop-filter: blur(8px);"
      >
        <div
          v-if="degraded"
          class="flex items-center gap-2 px-3 py-1 text-xs font-500 mr-auto anim-slide-in"
          style="background: rgba(255,59,92,0.15); border: 1px solid rgba(255,59,92,0.4); border-radius: 2px; color: #ff3b5c;"
        >
          <span class="anim-pulse-dot inline-block w-1.5 h-1.5 rounded-full" style="background: currentColor" />
          ⚠ 降级模式：仅规则引擎运行
        </div>

        <div class="ml-auto flex items-center gap-3">
          <div class="flex items-center gap-1.5 text-xs mono" style="color: #475569">
            <span class="anim-pulse-dot inline-block w-1.5 h-1.5 rounded-full" style="background: #00f0aa" />
            LIVE
          </div>
          <div class="text-xs mono" style="color: #475569">{{ currentTime }}</div>
          <button
            @click="toggleDegraded"
            class="text-xs px-2 py-1 transition-all"
            style="background: rgba(0,200,248,0.06); border: 1px solid rgba(0,200,248,0.15); border-radius: 2px; color: #475569;"
            title="切换降级模式（演示）"
          >
            模拟降级
          </button>
          <button
            class="relative text-xs px-2 py-1 transition-all"
            :style="{
              background: alertCount > 0 ? 'rgba(255,59,92,0.08)' : 'rgba(0,200,248,0.06)',
              border: `1px solid ${alertCount > 0 ? 'rgba(255,59,92,0.3)' : 'rgba(0,200,248,0.15)'}`,
              borderRadius: '2px',
              color: alertCount > 0 ? '#ff3b5c' : '#475569',
            }"
          >
            ⚡ {{ alertCount > 0 ? `${alertCount} 告警` : '无告警' }}
          </button>
        </div>
      </header>

      <!-- 告警横幅 -->
      <div
        v-if="showAlert"
        class="flex-shrink-0 flex items-center justify-between px-4 py-2 text-xs anim-slide-in"
        style="background: rgba(255,176,32,0.12); border-bottom: 1px solid rgba(255,176,32,0.3); color: #ffb020;"
      >
        <span>{{ alertMsg }}</span>
        <button @click="showAlert = false" style="color: #ffb020; opacity: 0.6">✕</button>
      </div>

      <!-- 降级横幅（约束 §4.1：红色横幅提示） -->
      <div
        v-if="degraded"
        class="flex-shrink-0 flex items-center justify-center px-4 py-1.5 text-xs font-600 glow-red"
        style="background: rgba(255,59,92,0.12); border-bottom: 1px solid rgba(255,59,92,0.3); color: #ff3b5c; letter-spacing: 0.05em;"
      >
        ⚠ 降级模式：仅规则引擎运行 — 大模型 Agent 离线
      </div>

      <main class="flex-1 overflow-auto p-4">
        <RouterView :key="route.fullPath" />
      </main>
    </div>
  </div>
</template>
