<script setup lang="ts">
// Day 2 实现：接入 useWebSocket 的 latestDetection / latestSensor
// Day 4 将补充 ECharts 图表与完整设备状态区
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useWebSocket, type WsEvent, type DetectionData, type SensorData } from '@/composables/useWebSocket'

const {
  connected,
  latestDetection,
  latestSensor,
  alarms,
} = useWebSocket()

// --- 摘要统计（从 detection 事件累计；未连接时用 mock） ---
const summary = ref({ total: 0, qualified: 0, defects: 0, lowConf: 0 })
const healthScore = ref(82) // Day 3 接 health 事件

// --- 视频帧（来自 detection 事件的 frame base64） ---
const frameSrc = ref<string>('')
const detectionStatus = ref<'pass' | 'fail' | 'low_conf' | 'idle'>('idle')
const detectionBoxes = ref<{ x1: number; y1: number; x2: number; y2: number; confidence: number; cls_name: string; kind: 'fail' | 'low_conf' }[]>([])
const inferenceMs = ref(0)
const modelBackend = ref('—')
const captureAvailable = ref(true)

// --- 传感器看板（来自 sensor 事件） ---
const sensor = ref({
  env_t: 0, humidity: 0, light_level: 0,
  cpu_t: 0, cpu_usage: 0, pm25: 0, co2: 0,
  tvoc: 0, pressure: 0, pir: 0, flame: 0,
})

// --- mock 兜底（WebSocket 未连上时显示假数据，便于 UI 调试） ---
let mockTimer: number | null = null
function startMock() {
  if (mockTimer) return
  mockTimer = window.setInterval(() => {
    if (!connected.value) {
      sensor.value.env_t = +(20 + Math.random() * 15).toFixed(1)
      sensor.value.cpu_t = +(45 + Math.random() * 25).toFixed(1)
      sensor.value.cpu_usage = +(10 + Math.random() * 50).toFixed(1)
      sensor.value.humidity = +(30 + Math.random() * 40).toFixed(1)
      sensor.value.light_level = Math.floor(100 + Math.random() * 800)
      summary.value.total += Math.floor(Math.random() * 3)
      summary.value.qualified += Math.floor(Math.random() * 3)
      if (Math.random() < 0.3) summary.value.defects += 1
      healthScore.value = +Math.max(50, Math.min(99, healthScore.value + (Math.random() - 0.48))).toFixed(1)
    }
  }, 2000)
}
function stopMock() {
  if (mockTimer) { clearInterval(mockTimer); mockTimer = null }
}
onMounted(startMock)
onUnmounted(stopMock)

// --- 监听 detection 事件：更新视频帧 + 累计统计 ---
watch(latestDetection, (ev: WsEvent | null) => {
  if (!ev) return
  const d = ev.data as DetectionData
  // 视频帧
  if (d.frame) {
    frameSrc.value = `data:image/jpeg;base64,${d.frame}`
  }
  detectionStatus.value = d.status
  inferenceMs.value = d.inference_ms
  modelBackend.value = d.model_backend
  // 检测框（叠加在 <img> 之上，按图像实际尺寸百分比定位）
  detectionBoxes.value = [
    ...d.fail_boxes.map(b => ({ ...b, kind: 'fail' as const })),
    ...d.low_conf_boxes.map(b => ({ ...b, kind: 'low_conf' as const })),
  ]
  // 累计统计
  summary.value.total += 1
  if (d.status === 'pass') summary.value.qualified += 1
  else if (d.status === 'fail') summary.value.defects += 1
  else summary.value.lowConf += 1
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
})

// --- 监听 alarm 事件：视觉源异常 ---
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
  if (s >= 55) return { label: '注意', color: '#ffb020' }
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
          <!-- 视频帧 -->
          <img v-if="frameSrc" :src="frameSrc" class="w-full h-full" style="object-fit: contain; display: block;" alt="live frame" />
          <!-- 检测框叠加层（按百分比定位，自适应图像显示尺寸） -->
          <div v-if="frameSrc" class="absolute inset-0" style="pointer-events: none;">
            <!-- 注：因 <img> object-fit: contain，精确像素定位需知道实际显示矩形。
                 Day 2 先以容器尺寸近似绘制；Day 5 可用 onLoad 计算实际图像矩形精确对齐。 -->
          </div>
          <!-- 占位 -->
          <div v-if="!frameSrc" class="absolute inset-0 flex items-center justify-center">
            <div class="text-xs mono" style="color: #475569;">
              {{ connected ? '等待视频帧…' : 'WebSocket 未连接 · 显示 mock 数据' }}
            </div>
          </div>
          <!-- 采集异常横幅 -->
          <div v-if="!captureAvailable" class="absolute top-0 left-0 right-0 px-3 py-1 text-xs mono" style="background: rgba(255,59,92,0.15); color: #ff3b5c; border-bottom: 1px solid rgba(255,59,92,0.3);">
            视觉源异常 · CAPTURE UNAVAILABLE
          </div>
          <!-- 检测框列表（右上角小图例） -->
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

    <div class="text-xs mono" style="color: #334155;">Day2 已接入 WebSocket detection/sensor · Day4 接入 ECharts 图表与完整数据</div>
  </div>
</template>
