<script setup lang="ts">
// Day 1 脚手架占位：仪表盘
// 完整实现见 Day 4（plan.md：前端仪表盘卡片 + ECharts 图表 + 设备状态区）
// 现仅复刻设计稿静态布局，数据用 mock，Day2 起接 useWebSocket
import { ref, onMounted, onUnmounted } from 'vue'

// --- mock 实时数据（Day2 替换为 useWebSocket 的 latestSensor / latestDetection）---
const sensor = ref({
  temperature: 62.4, humidity: 45.2, light: 830,
  cpuTemp: 58.1, cpuUsage: 34.5, pm25: 18.3, co2: 412,
  tvoc: 0.21, pressure: 1013.2, pir: false, flame: false,
})
const summary = ref({ total: 1247, qualified: 1183, defects: 64 })
const healthScore = ref(82)

let timer: number | null = null

onMounted(() => {
  timer = window.setInterval(() => {
    sensor.value.temperature = +(sensor.value.temperature + (Math.random() - 0.5) * 0.8).toFixed(1)
    sensor.value.cpuTemp = +(sensor.value.cpuTemp + (Math.random() - 0.5) * 1.2).toFixed(1)
    sensor.value.cpuUsage = +Math.max(5, Math.min(95, sensor.value.cpuUsage + (Math.random() - 0.5) * 8)).toFixed(1)
    summary.value.total += Math.floor(Math.random() * 3)
    summary.value.qualified += Math.floor(Math.random() * 3)
    if (Math.random() < 0.3) summary.value.defects += 1
    healthScore.value = +Math.max(50, Math.min(99, healthScore.value + (Math.random() - 0.48))).toFixed(1)
  }, 2000)
})
onUnmounted(() => { if (timer) clearInterval(timer) })

const passRate = () => ((summary.value.qualified / summary.value.total) * 100).toFixed(1)

function healthLevel(s: number) {
  if (s >= 85) return { label: '优良', color: '#00f0aa' }
  if (s >= 70) return { label: '正常', color: '#00c8f8' }
  if (s >= 55) return { label: '注意', color: '#ffb020' }
  return { label: '危险', color: '#ff3b5c' }
}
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
          <span class="stat-value text-2xl" style="color: #00f0aa;">{{ passRate() }}</span>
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
        <div class="text-xs mb-3 flex items-center gap-2" style="color: #64748b;">
          <span class="anim-pulse-dot inline-block w-1.5 h-1.5 rounded-full" style="background: #ff3b5c;" />
          实时视频 · LIVE FEED
        </div>
        <div class="flex items-center justify-center grid-scan" style="height: 300px; background: #0e1a2e; border: 1px solid rgba(0,200,248,0.1); border-radius: 2px;">
          <div class="text-xs mono" style="color: #475569;">视频流占位 · Day2 接入 WebSocket detection</div>
        </div>
      </div>
      <div class="panel p-4" style="width: 320px;">
        <div class="text-xs mb-3" style="color: #64748b;">传感器看板 · SENSORS</div>
        <div class="flex flex-col gap-2 text-xs">
          <div class="flex justify-between"><span style="color: #64748b;">环境温度</span><span class="mono stat-value" style="color: #00c8f8;">{{ sensor.temperature }} ℃</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">CPU 温度</span><span class="mono stat-value" :style="{ color: sensor.cpuTemp > 80 ? '#ff3b5c' : '#00c8f8' }">{{ sensor.cpuTemp }} ℃</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">CPU 占用</span><span class="mono stat-value" style="color: #00f0aa;">{{ sensor.cpuUsage }} %</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">湿度</span><span class="mono stat-value" style="color: #e2e8f0;">{{ sensor.humidity }} %</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">光照</span><span class="mono stat-value" style="color: #e2e8f0;">{{ sensor.light }}</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">PM2.5</span><span class="mono stat-value" style="color: #e2e8f0;">{{ sensor.pm25 }}</span></div>
          <div class="flex justify-between"><span style="color: #64748b;">CO₂</span><span class="mono stat-value" style="color: #e2e8f0;">{{ sensor.co2 }} ppm</span></div>
        </div>
      </div>
    </div>

    <div class="text-xs mono" style="color: #334155;">Day1 脚手架占位 · Day4 接入 ECharts 图表与完整数据</div>
  </div>
</template>
