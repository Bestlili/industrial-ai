<script setup lang="ts">
// Day 3 实现：Agent 聊天框（云端 /api/agent/chat）
// 边云协同架构 B：前端调云端 8081，云端调边缘 8080 + LLM
import { ref, nextTick, onMounted } from 'vue'
import { agentApi } from '@/api'

interface ChatMsg {
  role: 'user' | 'agent' | 'system'
  content: string
  degraded?: boolean
  tools?: string[]
  actions?: string[]
  duration_ms?: number
  ts: number
}

const messages = ref<ChatMsg[]>([])
const input = ref('')
const loading = ref(false)
const sessionId = ref<string>(localStorage.getItem('agent_session') || '')
const scrollEl = ref<HTMLDivElement | null>(null)

const suggestions = [
  '当前设备温度如何？',
  '最近一小时的缺陷检测结果',
  '设备健康度评估',
  '生成今日维护报告',
  '开启风扇散热',
]

onMounted(() => {
  if (!sessionId.value) {
    sessionId.value = 'web-' + Math.random().toString(36).slice(2, 10)
    localStorage.setItem('agent_session', sessionId.value)
  }
  messages.value.push({
    role: 'system',
    content: '已连接云端 Agent。可询问设备温度、缺陷统计、健康度，或要求生成报告/控制风扇。',
    ts: Date.now(),
  })
})

async function send(text?: string) {
  const q = (text ?? input.value).trim()
  if (!q || loading.value) return
  input.value = ''
  messages.value.push({ role: 'user', content: q, ts: Date.now() })
  await scrollToBottom()
  loading.value = true
  try {
    const res = await agentApi.chat(sessionId.value, q)
    if (res.code !== 0 && res.code !== '0') {
      messages.value.push({
        role: 'agent',
        content: `调用失败：${res.message}`,
        ts: Date.now(),
      })
    } else {
      const d = res.data as any
      messages.value.push({
        role: 'agent',
        content: d?.final_reply || '(空回复)',
        degraded: d?.degraded,
        tools: d?.tools_called,
        actions: d?.actions,
        duration_ms: d?.duration_ms,
        ts: Date.now(),
      })
    }
  } catch (e: any) {
    messages.value.push({
      role: 'agent',
      content: `网络错误：${e?.message || e}`,
      ts: Date.now(),
    })
  } finally {
    loading.value = false
    await scrollToBottom()
  }
}

async function scrollToBottom() {
  await nextTick()
  if (scrollEl.value) {
    scrollEl.value.scrollTop = scrollEl.value.scrollHeight
  }
}

function formatTools(t?: string[]): string {
  if (!t || !t.length) return ''
  return t.map((x) => (typeof x === 'string' ? x : JSON.stringify(x))).join(', ')
}
</script>

<template>
  <div class="flex flex-col gap-4" style="height: calc(100vh - 96px);">
    <div class="panel p-4 flex flex-col flex-1 overflow-hidden">
      <!-- Header -->
      <div class="flex items-center justify-between mb-3 pb-3" style="border-bottom: 1px solid rgba(0,200,248,0.1);">
        <div>
          <div class="text-sm font-500" style="color: #00c8f8;">Agent 智能助手</div>
          <div class="text-xs mono" style="font-size: 9px; color: #475569; letter-spacing: 0.1em;">
            SESSION {{ sessionId.slice(0, 12) }} · CLOUD LLM
          </div>
        </div>
        <div class="text-xs mono" style="color: #64748b;">
          DeepSeek · 5s 超时降级
        </div>
      </div>

      <!-- Messages -->
      <div ref="scrollEl" class="flex-1 overflow-y-auto flex flex-col gap-3 pr-1">
        <div
          v-for="(m, i) in messages"
          :key="i"
          class="flex"
          :class="m.role === 'user' ? 'justify-end' : 'justify-start'"
        >
          <div
            class="max-w-[80%] px-3 py-2 text-xs"
            :style="{
              background: m.role === 'user' ? 'rgba(0,200,248,0.12)' : m.role === 'system' ? 'rgba(100,116,139,0.1)' : 'rgba(0,240,170,0.06)',
              border: `1px solid ${m.role === 'user' ? 'rgba(0,200,248,0.3)' : m.role === 'system' ? 'rgba(100,116,139,0.2)' : 'rgba(0,240,170,0.2)'}`,
              borderRadius: '2px',
              color: '#e2e8f0',
            }"
          >
            <div v-if="m.role !== 'user'" class="text-xs mono mb-1" style="font-size: 9px; color: #64748b; letter-spacing: 0.1em;">
              {{ m.role === 'agent' ? 'AGENT' : 'SYSTEM' }}
              <span v-if="m.degraded" style="color: #ffb020;">· DEGRADED</span>
              <span v-if="m.duration_ms" style="color: #475569;">· {{ m.duration_ms }}ms</span>
            </div>
            <div class="whitespace-pre-wrap">{{ m.content }}</div>
            <div v-if="m.tools && m.tools.length" class="mt-1 text-xs mono" style="font-size: 9px; color: #475569;">
              tools: {{ formatTools(m.tools) }}
            </div>
            <div v-if="m.actions && m.actions.length" class="mt-1 text-xs mono" style="font-size: 9px; color: #ffb020;">
              actions: {{ m.actions.join('; ') }}
            </div>
          </div>
        </div>
        <div v-if="loading" class="flex justify-start">
          <div class="px-3 py-2 text-xs" style="background: rgba(0,240,170,0.06); border: 1px solid rgba(0,240,170,0.2); border-radius: 2px; color: #64748b;">
            <span class="anim-pulse-dot inline-block w-1.5 h-1.5 rounded-full mr-1" style="background: #00f0aa;" />
            Agent 思考中...
          </div>
        </div>
      </div>

      <!-- Suggestions -->
      <div class="flex flex-wrap gap-2 mt-3 mb-2">
        <button
          v-for="s in suggestions"
          :key="s"
          @click="send(s)"
          :disabled="loading"
          class="px-2 py-1 text-xs transition-all"
          style="background: rgba(0,200,248,0.05); border: 1px solid rgba(0,200,248,0.15); border-radius: 2px; color: #94a3b8;"
        >
          {{ s }}
        </button>
      </div>

      <!-- Input -->
      <div class="flex gap-2">
        <input
          v-model="input"
          @keydown.enter="send()"
          :disabled="loading"
          placeholder="询问设备状态、缺陷统计、健康度，或要求生成报告..."
          class="flex-1 px-3 py-2 text-xs"
          style="background: #0e1a2e; border: 1px solid rgba(0,200,248,0.2); border-radius: 2px; color: #e2e8f0; outline: none;"
        />
        <button
          @click="send()"
          :disabled="loading || !input.trim()"
          class="px-4 py-2 text-xs font-500 transition-all"
          style="background: rgba(0,200,248,0.15); border: 1px solid rgba(0,200,248,0.4); border-radius: 2px; color: #00c8f8;"
        >
          发送
        </button>
      </div>
    </div>
  </div>
</template>
