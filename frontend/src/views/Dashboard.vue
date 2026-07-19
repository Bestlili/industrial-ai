<script setup lang="ts">
// Day 4 实现：接入 useWebSocket 的 latestDetection / latestSensor / latestHealth
// + ECharts 图表（CPU 温度趋势 / 健康度趋势 / 缺陷分布）
// + 设备状态区（风扇状态 + 规则引擎状态）
import { ref, computed, watch, onMounted, onUnmounted, shallowRef } from 'vue'
import { useWebSocket, type WsEvent, type DetectionData, type SensorData, type HealthData } from '@/composables/useWebSocket'
import { controlApi, edgeApi } from '@/api'
import * as echarts from 'echarts/core'
import { LineChart, GaugeChart, PieChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, TitleComponent, LegendComponent, GraphicComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([LineChart, GaugeChart, PieChart, GridComponent, TooltipComponent, TitleComponent, LegendComponent, GraphicComponent, CanvasRenderer])

const {
  connected,
  latestDetection,
  latestSensor,
  latestHealth,
  alarms,
} = useWebSocket()

// --- 摘要统计 ---
const summary = ref({ total: 0, qualified: 0, defects: 0, lowConf: 0 })
const healthScore = ref(82)
const healthLevelName = ref<'normal' | 'attention' | 'risk'>('normal')

// --- 视频帧 ---
const frameSrc = ref<string>('')
const detectionStatus = ref<'pass' | 'fail' | 'low_conf' | 'idle'>('idle')
const detectionBoxes = ref<{ x1: number; y1: number; x2: number; y2: number; confidence: number; cls_name: string; kind: 'fail' | 'low_conf' }[]>([])
const inferenceMs = ref(0)
const modelBackend = ref('—')
const captureAvailable = ref(true)

// --- 传感器看板 ---
const sensor = ref({
  env_t: 0, humidity: 0, light_level: 0,
  cpu_t: 0, cpu_usage: 0, pm25: 0, co2: 0,
  tvoc: 0, pressure: 0, pir: 0, flame: 0,
})

// --- 设备状态（风扇 + 规则引擎） ---
const fanState = ref<{ state: string; source: string; updated_at: number; retries: number; last_error: string }>({
  state: 'off', source: 'init', updated_at: 0, retries: 0, last_error: '',
})
const ruleEngine = ref<{ running: boolean; tick_count: number; last_cpu_t: number; rules: Record<string, number> }>({
  running: false, tick_count: 0, last_cpu_t: 0, rules: {},
})
const fanLoading = ref(false)

// --- ECharts 实例（shallowRef 避免 Vue 深度代理） ---
const cpuChartEl = ref<HTMLDivElement | null>(null)
const healthChartEl = ref<HTMLDivElement | null>(null)
const defectChartEl = ref<HTMLDivElement | null>(null)
const cpuChart = shallowRef<echarts.ECharts | null>(null)
const healthChart = shallowRef<echarts.ECharts | null>(null)
const defectChart = shallowRef<echarts.ECharts | null>(null)

// 历史数据缓冲（最近 60 个点）
const cpuHistory = ref<{ t: string; cpu_t: number; cpu_usage: number }[]>([])
const healthHistory = ref<{ t: string; score: number }[]>([])
const defectByType = ref<Record<string, number>>({})

// --- mock 兜底 ---
let mockTimer: number | null = null
function startMock() {
  if (mockTimer) return
  mockTimer = window.setInterval(() => {
    if (!connected.value) {
      sensor.value.env_t = +(20 + Math.random() * 15).toFixed(1)
      sensor.value.cpu_t = +(45 + Math.random() * 25).toFixed(1)
      sensor.value.cpu_usage = +(10 + Math.random() * 50).toFixed(1)
      sensor.value.humidity = +(30 + Math.random() * 40).toFixed(1)
      summary.value.total += Math.floor(Math.random() * 3)
      summary.value.qualified += Math.floor(Math.random() * 3)
      if (Math.random() < 0.3) summary.value.defects += 1
      healthScore.value = +Math.max(50, Math.min(99, healthScore.value + (Math.random() - 0.48))).toFixed(1)
      pushCpuHistory(sensor.value.cpu_t, sensor.value.cpu_usage)
      pushHealthHistory(healthScore.value)
    }
  }, 2000)
}
function stopMock() {
  if (mockTimer) { clearInterval(mockTimer); mockTimer = null }
}

function pushCpuHistory(cpu_t: number, cpu_usage: number) {
  const t = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  cpuHistory.value.push({ t, cpu_t, cpu_usage })
  if (cpuHistory.value.length > 60) cpuHistory.value.shift()
  updateCpuChart()
}

function pushHealthHistory(score: number) {
  const t = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  healthHistory.value.push({ t, score })
  if (healthHistory.value.length > 60) healthHistory.value.shift()
  updateHealthChart()
}

// --- ECharts 初始化 ---
function initCharts() {
  if (cpuChartEl.value && !cpuChart.value) {
    cpuChart.value = echarts.init(cpuChartEl.value, undefined, { renderer: 'canvas' })
    updateCpuChart()
  }
  if (healthChartEl.value && !healthChart.value) {
    healthChart.value = echarts.init(healthChartEl.value, undefined, { renderer: 'canvas' })
    updateHealthChart()
  }
  if (defectChartEl.value && !defectChart.value) {
    defectChart.value = echarts.init(defectChartEl.value, undefined, { renderer: 'canvas' })
    updateDefectChart()
  }
}

function updateCpuChart() {
  if (!cpuChart.value) return
  const data = cpuHistory.value
  cpuChart.value.setOption({
    grid: { left: 40, right: 40, top: 20, bottom: 24 },
    tooltip: { trigger: 'axis' },
    legend: { data: ['CPU温度', 'CPU占用'], textStyle: { color: '#64748b', fontSize: 10 }, top: 0 },
    xAxis: { type: 'category', data: data.map(d => d.t), axisLabel: { color: '#475569', fontSize: 9 }, axisLine: { lineStyle: { color: '#1e293b' } } },
    yAxis: [
      { type: 'value', name: '℃', nameTextStyle: { color: '#64748b', fontSize: 9 }, axisLabel: { color: '#475569', fontSize: 9 }, splitLine: { lineStyle: { color: 'rgba(30,41,59,0.5)' } } },
      { type: 'value', name: '%', nameTextStyle: { color: '#64748b', fontSize: 9 }, axisLabel: { color: '#475569', fontSize: 9 }, splitLine: { show: false } },
    ],
    series: [
      { name: 'CPU温度', type: 'line', smooth: true, symbol: 'none', data: data.map(d => d.cpu_t), lineStyle: { color: '#ff3b5c', width: 1.5 }, areaStyle: { color: 'rgba(255,59,92,0.1)' } },
      { name: 'CPU占用', type: 'line', smooth: true, symbol: 'none', yAxisIndex: 1, data: data.map(d => d.cpu_usage), lineStyle: { color: '#00f0aa', width: 1.5 } },
    ],
  })
}

function updateHealthChart() {
  if (!healthChart.value) return
  const data = healthHistory.value
  const score = healthScore.value
  healthChart.value.setOption({
    series: [
      {
        type: 'gauge',
        radius: '90%',
        center: ['50%', '60%'],
        min: 0, max: 100,
        progress: { show: true, width: 10, itemStyle: { color: healthLevel(score).color } },
        axisLine: { lineStyle: { width: 10, color: [[0.6, '#ff3b5c'], [0.85, '#ffb020'], [1, '#00f0aa']] } },
        axisTick: { show: false },
        splitLine: { length: 8, lineStyle: { color: '#1e293b' } },
        axisLabel: { color: '#475569', fontSize: 9, distance: 12 },
        pointer: { width: 3, length: '60%', itemStyle: { color: healthLevel(score).color } },
        detail: { valueAnimation: true, formatter: '{value}', color: healthLevel(score).color, fontSize: 20, offsetCenter: [0, '30%'] },
        title: { show: false },
        data: [{ value: score }],
      },
      {
        type: 'line',
        xAxis: { show: false },
        yAxis: { show: false },
        grid: { left: 0, right: 0, top: '70%', bottom: 0 },
        data: data.map(d => d.score),
        symbol: 'none',
        lineStyle: { color: 'rgba(0,200,248,0.4)', width: 1 },
      },
    ],
  })
}

function updateDefectChart() {
  if (!defectChart.value) return
  const entries = Object.entries(defectByType.value)
  if (!entries.length) {
    defectChart.value.setOption({
      title: { text: '暂无缺陷数据', textStyle: { color: '#475569', fontSize: 11 }, left: 'center', top: 'center' },
    })
    return
  }
  defectChart.value.setOption({
    title: { text: '' },
    tooltip: { trigger: 'item' },
    legend: { bottom: 0, textStyle: { color: '#64748b', fontSize: 10 } },
    series: [{
      type: 'pie',
      radius: ['40%', '70%'],
      center: ['50%', '45%'],
      label: { color: '#94a3b8', fontSize: 10 },
      data: entries.map(([name, value]) => ({ name, value })),
      itemStyle: { borderColor: '#0e1a2e', borderWidth: 2 },
    }],
  })
}

// --- 监听 detection 事件 ---
watch(latestDetection, (ev: WsEvent | null) => {
  if (!ev) return
  const d = ev.data as DetectionData
  if (d.frame) {
    frameSrc.value = `data:image/jpeg;base64,${d.frame}`
  }
  detectionStatus.value = d.status
  inferenceMs.value = d.inference_ms
  modelBackend.value = d.model_backend
  detectionBoxes.value = [
    ...d.fail_boxes.map(b => ({ ...b, kind: 'fail' as const })),
    ...d.low_conf_boxes.map(b => ({ ...b, kind: 'low_conf' as const })),
  ]
  summary.value.total += 1
  if (d.status === 'pass') summary.value.qualified += 1
  else if (d.status === 'fail') summary.value.defects += 1
  else summary.value.lowConf += 1
  // 累计缺陷类型
  for (const b of d.fail_boxes) {
    defectByType.value[b.cls_name] = (defectByType.value[b.cls_name] || 0) + 1
  }
  updateDefectChart()
})

// --- 监听 sensor 事件 ---
watch(latestSensor, (ev: WsEvent | null) => {
  if (!ev) return
  const d = ev.data as SensorData
  sensor.value.env_t = d.env_t ?? sensor.value.env_t
  sensor.value.humidity = d.humidity ?? sensor.value.humidity
  sensor.value.light_level = d.light_level ?? sensor.value.light_level
  sensor.value.cpu_t = d.cpu_t ?? sensor.value.cpu_t
  sensor.value.cpu_usage = d.cpu_usage ?? sensor.value.cpu_usage
  sensor.value.pm25 = d.pm25 ?? sensor.value.pm25
  sensor.value.co2 = d.co2 ?? sensor.value.co2
  sensor.value.tvoc = d.tvoc ?? sensor.value.tvoc
  sensor.value.pressure = d.pressure ?? sensor.value.pressure
  sensor.value.pir = d.pir ?? sensor.value.pir
  sensor.value.flame = d.flame ?? sensor.value.flame
  if (d.cpu_t != null) {
    pushCpuHistory(d.cpu_t, d.cpu_usage ?? 0)
  }
})

// --- 监听 health 事件 ---
watch(latestHealth, (ev: WsEvent | null) => {
  if (!ev) return
  const d = ev.data as HealthData
  healthScore.value = d.score
  healthLevelName.value = d.level
  pushHealthHistory(d.score)
})

// --- 监听 alarm 事件 ---
watch(alarms, (list: WsEvent[]) => {
  const latest = list[list.length - 1]
  if (latest && (latest.data as { code?: string }).code === 'CAPTURE_UNAVAILABLE') {
    captureAvailable.value = false
  }
}, { deep: true })

// --- 派生显示 ---
const passRate = computed(() => {
  if (summary.value.total === 0) return '—'
  return ((summary.value.qualified / summary.value.total) * 100).toFixed(1)
})

function healthLevel(s: number) {
  if (s >= 85) return { label: '优良', color: '#00f0aa' }
  if (s >= 70) return { label: '正常', color: '#00c8f8' }
  if (s >= 60) return { label: '注意', color: '#ffb020' }
  return { label: '危险', color: '#ff3b5c' }
}

const statusBadge = computed(() => {
  switch (detectionStatus.value) {
    case 'fail': return { label: 'FAIL', color: '#ff3b5c' }
    case 'low_conf': return { label: 'LOW_CONF', color: '#ffb020' }
    case 'pass': return { label: 'PASS', color: '#00f0aa' }
    default: return { label: 'IDLE', color: '#64748b' }
  }
})

// --- 风扇控制 ---
async function refreshFanState() {
  try {
    const res = await controlApi.fanState()
    if (res.code === 0 || res.code === '0') fanState.value = res.data as any
  } catch (e) { /* ignore */ }
}

async function toggleFan(target: 'on' | 'off') {
  if (fanLoading.value) return
  fanLoading.value = true
  try {
    await controlApi.fan(target, 'user')
    await refreshFanState()
  } finally {
    fanLoading.value = false
  }
}

async function refreshRuleEngine() {
  try {
    const res = await controlApi.ruleEngineStatus()
    if (res.code === 0 || res.code === '0') ruleEngine.value = res.data as any
  } catch (e) { /* ignore */ }
}

// --- 窗口 resize ---
function handleResize() {
  cpuChart.value?.resize()
  healthChart.value?.resize()
  defectChart.value?.resize()
}

let statusTimer: number | null = null

onMounted(() => {
  startMock()
  initCharts()
  window.addEventListener('resize', handleResize)
  refreshFanState()
  refreshRuleEngine()
  statusTimer = window.setInterval(() => {
    refreshFanState()
    refreshRuleEngine()
  }, 5000)
})

onUnmounted(() => {
  stopMock()
  window.removeEventListener('resize', handleResize)
  if (statusTimer) clearInterval(statusTimer)
  cpuChart.value?.dispose()
  healthChart.value?.dispose()
  defectChart.value?.dispose()
})
</script>

<template>
  <div class="flex flex-col gap-4">
    <!-- 顶部统计卡片行 -->
    <div class="flex gap-4">
      <div class="panel p-4 flex flex-col gap-1 relative overflow-hidden flex-1">
        <div class="text-xs font-500" style="color: #64748b;">检测总数</div>
        <div class="text-xs mono" style="font-size: 9px; color: #334155; letter-spacing: 0.1em;">TOTAL INSPECTIONS</div>
        <div class="flex items-end gap-1 mt-1">
          <span class="stat-value text-2xl" style="color: #00c8f8;">{{ summary.total }}</span>
          <span class="text-xs mb-0.5" style="color: #475569;">件</span>
        </div>
      </div>
      <div class="panel p-4 flex flex-col gap-1 relative overflow-hidden flex-1">
        <div class="text-xs font-500" style="color: #64748b;">合格率</div>
        <div class="text-xs mono" style="font-size: 9px; color: #334155; letter-spacing: 0.1em;">PASS RATE</div>
        <div class="flex items-end gap-1 mt-1">
          <span class="stat-value text-2xl" style="color: #00f0aa;">{{ passRate }}</span>
          <span class="text-xs mb-0.5" style="color: #475569;">%</span>
        </div>
      </div>
      <div class="panel p-4 flex flex-col gap-1 relative overflow-hidden flex-1">
        <div class="text-xs font-500" style="color: #64748b;">缺陷数</div>
        <div class="text-xs mono" style="font-size: 9px; color: #334155; letter-spacing: 0.1em;">DEFECTS</div>
        <div class="flex items-end gap-1 mt-1">
          <span class="stat-value text-2xl" style="color: #ff3b5c;">{{ summary.defects }}</span>
          <span class="text-xs mb-0.5" style="color: #475569;">件</span>
        </div>
      </div>
      <div class="panel p-4 flex flex-col gap-1 relative overflow-hidden flex-1">
        <div class="text-xs font-500" style="color: #64748b;">设备健康度</div>
        <div class="text-xs mono" style="font-size: 9px; color: #334155; letter-spacing: 0.1em;">HEALTH SCORE</div>
        <div class="flex items-end gap-2 mt-1">
          <span class="stat-value text-2xl" :style="{ color: healthLevel(healthScore).color }">{{ healthScore.toFixed(1) }}</span>
          <div class="mb-1 px-2 py-0.5 text-xs font-600" :style="{ background: healthLevel(healthScore).color + '20', border: '1px solid ' + healthLevel(healthScore).color + '50', borderRadius: '2px', color: healthLevel(healthScore).color }">
            {{ healthLevel(healthScore).label }}
          </div>
        </div>
        <div class="mt-1 h-1.5 rounded-full overflow-hidden" style="background: rgba(255,255,255,0.05);">
          <div class="h-full transition-all" style="transition-duration: 700ms;" :style="{ width: healthScore + '%', background: `linear-gradient(90deg, ${healthLevel(healthScore).color}80, ${healthLevel(healthScore).color})` }" />
        </div>
      </div>
    </div>

    <!-- 视频区 + 传感器 -->
    <div class="flex gap-4">
      <div class="panel p-4 flex-1" style="min-height: 360px;">
        <div class="text-xs mb-3 flex items-center justify-between" style="color: #64748b;">
          <div class="flex items-center gap-2">
            <span class="anim-pulse-dot inline-block w-1.5 h-1.5 rounded-full" :style="{ background: captureAvailable ? '#ff3b5c' : '#64748b' }" />
            实时视频 · LIVE FEED
          </div>
          <div class="flex items-center gap-3 mono" style="font-size: 10px;">
            <span :style="{ color: statusBadge.color }">{{ statusBadge.label }}</span>
            <span style="color: #475569;">{{ inferenceMs.toFixed(1) }}ms</span>
            <span style="color: #475569;">{{ modelBackend }}</span>
            <span :style="{ color: connected ? '#00f0aa' : '#ff3b5c' }">{{ connected ? 'WS●' : 'WS○' }}</span>
          </div>
        </div>
        <div class="relative grid-scan" style="height: 300px; background: #0e1a2e; border: 1px solid rgba(0,200,248,0.1); border-radius: 2px; overflow: hidden;">
          <img v-if="frameSrc" :src="frameSrc" class="w-full h-full" style="object-fit: contain; display: block;" alt="live frame" />
          <div v-if="!frameSrc" class="absolute inset-0 flex items-center justify-center">
            <div class="text-xs mono" style="color: #475569;">
              {{ connected ? '等待视频帧…' : 'WebSocket 未连接 · 显示 mock 数据' }}
            </div>
          </div>
          <div v-if="!captureAvailable" class="absolute top-0 left-0 right-0 px-3 py-1 text-xs mono" style="background: rgba(255,59,92,0.15); color: #ff3b5c; border-bottom: 1px solid rgba(255,59,92,0.3);">
            视觉源异常 · CAPTURE UNAVAILABLE
          </div>
          <div v-if="detectionBoxes.length" class="absolute bottom-2 right-2 px-2 py-1 text-xs mono" style="background: rgba(6,11,20,0.7); border: 1px solid rgba(0,200,248,0.2); border-radius: 2px; color: #e2e8f0;">
            <div v-for="(b, i) in detectionBoxes.slice(0, 5)" :key="i" class="flex gap-2">
              <span :style="{ color: b.kind === 'fail' ? '#ff3b5c' : '#ffb020' }">●</span>
              <span>{{ b.cls_name }}</span>
              <span style="color: #64748b;">{{ (b.confidence * 100).toFixed(0) }}%</span>
            </div>
          </div>
        </div>
      </div>
      <div class="panel p-4" style="width: 320px;">
        <div class="text-xs mb-3" style="color: #64748b;">传感器看板 · SENSORS</div>
        <div class="flex flex-col gap-2 text-xs">
          <div class="flex justify-between"><span style="color: #64748b;">环境温度</span><span class="mono stat-value" style="color: #00c8f8;">{{ sensor.env_t.toFixed(1) }} ℃</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">CPU 温度</span><span class="mono stat-value" :style="{ color: sensor.cpu_t > 80 ? '#ff3b5c' : '#00c8f8' }">{{ sensor.cpu_t.toFixed(1) }} ℃</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">CPU 占用</span><span class="mono stat-value" style="color: #00f0aa;">{{ sensor.cpu_usage.toFixed(1) }} %</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">湿度</span><span class="mono stat-value" style="color: #e2e8f0;">{{ sensor.humidity.toFixed(1) }} %</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">光照</span><span class="mono stat-value" style="color: #e2e8f0;">{{ sensor.light_level }}</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">PM2.5</span><span class="mono stat-value" style="color: #e2e8f0;">{{ sensor.pm25.toFixed(1) }}</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">CO₂</span><span class="mono stat-value" style="color: #e2e8f0;">{{ sensor.co2.toFixed(0) }} ppm</span></div>
        </div>
      </div>
    </div>

    <!-- ECharts 图表行 -->
    <div class="flex gap-4">
      <div class="panel p-4 flex-1">
        <div class="text-xs mb-2 flex items-center justify-between" style="color: #64748b;">
          <span>CPU 温度/占用趋势 · CPU TREND</span>
          <span class="mono" style="font-size: 9px; color: #475569;">最近 60 个采样点</span>
        </div>
        <div ref="cpuChartEl" style="height: 200px;"></div>
      </div>
      <div class="panel p-4" style="width: 280px;">
        <div class="text-xs mb-2" style="color: #64748b;">健康度仪表 · HEALTH GAUGE</div>
        <div ref="healthChartEl" style="height: 200px;"></div>
      </div>
      <div class="panel p-4" style="width: 280px;">
        <div class="text-xs mb-2" style="color: #64748b;">缺陷类型分布 · DEFECT TYPES</div>
        <div ref="defectChartEl" style="height: 200px;"></div>
      </div>
    </div>

    <!-- 设备状态 + 控制 -->
    <div class="flex gap-4">
      <div class="panel p-4 flex-1">
        <div class="text-xs mb-3 flex items-center justify-between" style="color: #64748b;">
          <span>风扇控制 · FAN CONTROL</span>
          <span class="mono" style="font-size: 9px; color: #475569;">约束 §4.3 幂等+回读+3次重试</span>
        </div>
        <div class="flex items-center gap-4">
          <div class="flex flex-col gap-1">
            <div class="text-xs" style="color: #64748b;">当前状态</div>
            <div class="flex items-center gap-2">
              <span class="inline-block w-2 h-2 rounded-full" :style="{ background: fanState.state === 'on' ? '#00f0aa' : '#475569' }" />
              <span class="stat-value mono text-base" :style="{ color: fanState.state === 'on' ? '#00f0aa' : '#94a3b8' }">{{ fanState.state.toUpperCase() }}</span>
            </div>
          </div>
          <div class="flex flex-col gap-1 text-xs">
            <div><span style="color: #64748b;">来源:</span> <span class="mono" style="color: #94a3b8;">{{ fanState.source }}</span></div>
            <div><span style="color: #64748b;">重试:</span> <span class="mono" style="color: #94a3b8;">{{ fanState.retries }}</span></div>
            <div v-if="fanState.last_error"><span style="color: #64748b;">错误:</span> <span class="mono" style="color: #ff3b5c;">{{ fanState.last_error }}</span></div>
          </div>
          <div class="flex gap-2 ml-auto">
            <button
              @click="toggleFan('on')"
              :disabled="fanLoading || fanState.state === 'on'"
              class="px-3 py-1.5 text-xs transition-all"
              style="background: rgba(0,240,170,0.1); border: 1px solid rgba(0,240,170,0.3); border-radius: 2px; color: #00f0aa;"
            >开启</button>
            <button
              @click="toggleFan('off')"
              :disabled="fanLoading || fanState.state === 'off'"
              class="px-3 py-1.5 text-xs transition-all"
              style="background: rgba(255,59,92,0.08); border: 1px solid rgba(255,59,92,0.3); border-radius: 2px; color: #ff3b5c;"
            >关闭</button>
          </div>
        </div>
      </div>
      <div class="panel p-4 flex-1">
        <div class="text-xs mb-3 flex items-center justify-between" style="color: #64748b;">
          <span>规则引擎 · RULE ENGINE</span>
          <span class="mono" style="font-size: 9px; color: #475569;">约束 §4.2 安全回路</span>
        </div>
        <div class="flex items-center gap-4 text-xs">
          <div class="flex items-center gap-2">
            <span class="inline-block w-2 h-2 rounded-full" :style="{ background: ruleEngine.running ? '#00f0aa' : '#475569' }" />
            <span :style="{ color: ruleEngine.running ? '#00f0aa' : '#94a3b8' }">{{ ruleEngine.running ? '运行中' : '已停止' }}</span>
          </div>
          <div><span style="color: #64748b;">tick:</span> <span class="mono" style="color: #94a3b8;">{{ ruleEngine.tick_count }}</span></div>
          <div><span style="color: #64748b;">最近 CPU:</span> <span class="mono" :style="{ color: ruleEngine.last_cpu_t > 80 ? '#ff3b5c' : '#00c8f8' }">{{ ruleEngine.last_cpu_t.toFixed(1) }}℃</span></div>
        </div>
        <div class="mt-2 text-xs mono" style="font-size: 9px; color: #475569;">
          R1: T&gt;{{ ruleEngine.rules.fan_on_temp || 50 }}℃ 开风扇 · R2: T&lt;{{ ruleEngine.rules.fan_off_temp || 40 }}℃ 关风扇 · R3: T&gt;{{ ruleEngine.rules.cpu_temp_alarm || 80 }}℃ 告警
        </div>
      </div>
    </div>

    <div class="text-xs mono" style="color: #334155;">Day4 已接入 ECharts + 设备状态 + 风扇控制 + 规则引擎状态</div>
  </div>
</template>
