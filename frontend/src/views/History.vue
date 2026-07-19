<script setup lang="ts">
// Day 6 实现：历史查询页
// 对应 plan.md Day 6：前端历史查询页，按时间/类型/状态检索检测记录 + 传感器历史
// 边云协同架构 B：历史数据走边缘端 8080（/api/detection/history + /api/sensor/history）
// 约束 §8.1：按天分表，后端跨表合并；§8.2：仅 fail 帧归档 7 天（前端默认查今天）
import { ref, computed, onMounted } from 'vue'
import { detectionApi, sensorApi } from '@/api'

type Tab = 'detection' | 'sensor'

interface DetectionRow {
  id: number
  timestamp: string
  image_id: string
  type: string
  confidence: number | null
  status: string
  image_path: string | null
  date: string
}
interface SensorRow {
  timestamp: string
  env_t: number | null
  humidity: number | null
  light_level: number | null
  cpu_t: number | null
  cpu_usage: number | null
  pm25: number | null
  co2: number | null
  tvoc: number | null
  pressure: number | null
  pir: number | null
  flame: number | null
  date: string
}

const tab = ref<Tab>('detection')

// --- 日期范围（默认今天，最多 7 天） ---
function todayStr(): string {
  return new Date().toISOString().slice(0, 10)
}
const startDate = ref<string>(todayStr())
const endDate = ref<string>(todayStr())

// --- 检测筛选 ---
const filterStatus = ref<string>('')        // pass / fail / low_conf
const filterType = ref<string>('')           // A6 / F4 / ...

// --- 分页 ---
const page = ref<number>(1)
const pageSize = ref<number>(20)
const total = ref<number>(0)
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))

// --- 数据 ---
const detectionRows = ref<DetectionRow[]>([])
const sensorRows = ref<SensorRow[]>([])

// --- 状态 ---
const loading = ref(false)
const errorMsg = ref<string>('')

// --- 状态标签 ---
function statusLabel(s: string): { text: string; color: string } {
  if (s === 'pass') return { text: '合格', color: '#16a34a' }
  if (s === 'fail') return { text: '缺陷', color: '#dc2626' }
  if (s === 'low_conf') return { text: '低置信', color: '#d97706' }
  return { text: s, color: '#64748b' }
}

// --- 时间格式化 ---
function fmtTime(s: string): string {
  if (!s) return '-'
  // 后端 timestamp 为 ISO 或带 T 的字符串
  const d = new Date(s)
  if (isNaN(d.getTime())) return s
  return d.toLocaleString('zh-CN', { hour12: false })
}

// --- 查询 ---
async function query() {
  if (loading.value) return
  loading.value = true
  errorMsg.value = ''
  try {
    if (tab.value === 'detection') {
      const res = await detectionApi.history({
        start: startDate.value,
        end: endDate.value,
        status: filterStatus.value,
        type: filterType.value,
        page: page.value,
        page_size: pageSize.value,
      })
      if (res.code !== 0 && res.code !== '0') {
        errorMsg.value = res.message || '查询失败'
        detectionRows.value = []
        total.value = 0
      } else {
        const d = res.data as any
        detectionRows.value = d.items || []
        total.value = d.total || 0
      }
    } else {
      const res = await sensorApi.history({
        start: startDate.value,
        end: endDate.value,
        page: page.value,
        page_size: pageSize.value,
      })
      if (res.code !== 0 && res.code !== '0') {
        errorMsg.value = res.message || '查询失败'
        sensorRows.value = []
        total.value = 0
      } else {
        const d = res.data as any
        sensorRows.value = d.items || []
        total.value = d.total || 0
      }
    }
  } catch (e: any) {
    errorMsg.value = `网络错误：${e?.message || e}`
  } finally {
    loading.value = false
  }
}

function switchTab(t: Tab) {
  if (tab.value === t) return
  tab.value = t
  page.value = 1
  total.value = 0
  detectionRows.value = []
  sensorRows.value = []
  errorMsg.value = ''
  // 切换 tab 时自动查一次
  query()
}

function onFilterChange() {
  page.value = 1
  query()
}

function goPage(p: number) {
  if (p < 1 || p > totalPages.value) return
  page.value = p
  query()
}

function resetFilters() {
  filterStatus.value = ''
  filterType.value = ''
  startDate.value = todayStr()
  endDate.value = todayStr()
  page.value = 1
  pageSize.value = tab.value === 'detection' ? 20 : 50
  query()
}

onMounted(() => {
  query()
})
</script>

<template>
  <div class="panel p-6">
    <div class="flex items-center justify-between mb-4">
      <div>
        <div class="text-xs" style="color: #64748b;">历史查询 · HISTORY</div>
        <div class="text-lg font-semibold mt-1" style="color: #0f172a;">检测与传感器历史</div>
      </div>
      <div class="flex gap-2">
        <button
          class="tab-btn"
          :class="{ active: tab === 'detection' }"
          @click="switchTab('detection')"
        >检测记录</button>
        <button
          class="tab-btn"
          :class="{ active: tab === 'sensor' }"
          @click="switchTab('sensor')"
        >传感器数据</button>
      </div>
    </div>

    <!-- 筛选区 -->
    <div class="filter-bar">
      <div class="filter-item">
        <label>开始日期</label>
        <input type="date" v-model="startDate" @change="onFilterChange" />
      </div>
      <div class="filter-item">
        <label>结束日期</label>
        <input type="date" v-model="endDate" @change="onFilterChange" />
      </div>
      <template v-if="tab === 'detection'">
        <div class="filter-item">
          <label>状态</label>
          <select v-model="filterStatus" @change="onFilterChange">
            <option value="">全部</option>
            <option value="pass">合格</option>
            <option value="fail">缺陷</option>
            <option value="low_conf">低置信</option>
          </select>
        </div>
        <div class="filter-item">
          <label>类型</label>
          <input
            type="text"
            v-model="filterType"
            placeholder="如 A6 / F4"
            @keyup.enter="onFilterChange"
          />
        </div>
      </template>
      <div class="filter-item">
        <label>每页</label>
        <select v-model="pageSize" @change="onFilterChange">
          <option v-if="tab === 'detection'" :value="10">10</option>
          <option v-if="tab === 'detection'" :value="20">20</option>
          <option v-if="tab === 'detection'" :value="50">50</option>
          <option v-if="tab !== 'detection'" :value="50">50</option>
          <option v-if="tab !== 'detection'" :value="100">100</option>
          <option v-if="tab !== 'detection'" :value="200">200</option>
        </select>
      </div>
      <div class="filter-actions">
        <button class="btn-primary" :disabled="loading" @click="query">
          {{ loading ? '查询中…' : '查询' }}
        </button>
        <button class="btn-ghost" @click="resetFilters">重置</button>
      </div>
    </div>

    <!-- 错误 -->
    <div v-if="errorMsg" class="error-bar">{{ errorMsg }}</div>

    <!-- 检测记录表 -->
    <div v-if="tab === 'detection'" class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>时间</th>
            <th>图像ID</th>
            <th>类型</th>
            <th>置信度</th>
            <th>状态</th>
            <th>归档路径</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!detectionRows.length && !loading">
            <td colspan="6" class="empty">暂无数据</td>
          </tr>
          <tr v-for="(r, i) in detectionRows" :key="`${r.date}-${r.id}-${i}`">
            <td class="mono">{{ fmtTime(r.timestamp) }}</td>
            <td class="mono">{{ r.image_id }}</td>
            <td>{{ r.type || '-' }}</td>
            <td class="mono">{{ r.confidence !== null ? r.confidence.toFixed(4) : '-' }}</td>
            <td>
              <span
                class="status-tag"
                :style="{ color: statusLabel(r.status).color, borderColor: statusLabel(r.status).color }"
              >{{ statusLabel(r.status).text }}</span>
            </td>
            <td class="mono small">{{ r.image_path || '-' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 传感器表 -->
    <div v-else class="table-wrap">
      <table class="data-table sensor-table">
        <thead>
          <tr>
            <th>时间</th>
            <th>环境温度</th>
            <th>湿度</th>
            <th>光照</th>
            <th>CPU温度</th>
            <th>CPU使用率</th>
            <th>PM2.5</th>
            <th>CO2</th>
            <th>TVOC</th>
            <th>气压</th>
            <th>PIR</th>
            <th>火焰</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!sensorRows.length && !loading">
            <td colspan="12" class="empty">暂无数据</td>
          </tr>
          <tr v-for="(r, i) in sensorRows" :key="`${r.date}-${r.timestamp}-${i}`">
            <td class="mono">{{ fmtTime(r.timestamp) }}</td>
            <td class="mono">{{ r.env_t ?? '-' }}</td>
            <td class="mono">{{ r.humidity ?? '-' }}</td>
            <td class="mono">{{ r.light_level ?? '-' }}</td>
            <td class="mono" :class="{ warn: r.cpu_t !== null && r.cpu_t > 60 }">{{ r.cpu_t ?? '-' }}</td>
            <td class="mono">{{ r.cpu_usage !== null ? r.cpu_usage + '%' : '-' }}</td>
            <td class="mono">{{ r.pm25 ?? '-' }}</td>
            <td class="mono">{{ r.co2 ?? '-' }}</td>
            <td class="mono">{{ r.tvoc ?? '-' }}</td>
            <td class="mono">{{ r.pressure ?? '-' }}</td>
            <td class="mono">{{ r.pir ?? '-' }}</td>
            <td class="mono" :class="{ warn: r.flame !== null && r.flame > 0 }">{{ r.flame ?? '-' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 分页 -->
    <div class="pager" v-if="total > 0">
      <span class="total">共 {{ total }} 条 · 第 {{ page }} / {{ totalPages }} 页</span>
      <div class="pager-btns">
        <button class="btn-ghost" :disabled="page <= 1" @click="goPage(page - 1)">上一页</button>
        <button class="btn-ghost" :disabled="page >= totalPages" @click="goPage(page + 1)">下一页</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tab-btn {
  padding: 6px 14px;
  border: 1px solid #cbd5e1;
  background: #fff;
  color: #475569;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13px;
  transition: all .15s;
}
.tab-btn.active {
  background: #0f172a;
  color: #fff;
  border-color: #0f172a;
}
.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 16px;
  align-items: flex-end;
  padding: 12px 14px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  margin-bottom: 14px;
}
.filter-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: #64748b;
}
.filter-item input, .filter-item select {
  padding: 4px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  font-size: 13px;
  color: #1e293b;
  min-width: 110px;
}
.filter-actions {
  display: flex;
  gap: 8px;
  margin-left: auto;
}
.btn-primary {
  padding: 6px 16px;
  background: #2563eb;
  color: #fff;
  border: none;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13px;
}
.btn-primary:disabled { opacity: .6; cursor: not-allowed; }
.btn-ghost {
  padding: 6px 14px;
  background: #fff;
  color: #475569;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13px;
}
.btn-ghost:disabled { opacity: .5; cursor: not-allowed; }
.error-bar {
  margin: 10px 0;
  padding: 8px 12px;
  background: #fef2f2;
  color: #b91c1c;
  border: 1px solid #fecaca;
  border-radius: 6px;
  font-size: 13px;
}
.table-wrap {
  overflow-x: auto;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}
.data-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.data-table th {
  background: #f1f5f9;
  color: #475569;
  font-weight: 600;
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid #e2e8f0;
  white-space: nowrap;
}
.data-table td {
  padding: 7px 10px;
  border-bottom: 1px solid #f1f5f9;
  color: #1e293b;
}
.data-table tbody tr:hover { background: #f8fafc; }
.sensor-table td, .sensor-table th { font-size: 12px; }
.mono { font-family: 'Consolas', 'Monaco', monospace; }
.small { font-size: 11px; color: #64748b; }
.empty {
  text-align: center;
  color: #94a3b8;
  padding: 24px 0;
}
.status-tag {
  display: inline-block;
  padding: 1px 8px;
  border: 1px solid;
  border-radius: 10px;
  font-size: 12px;
}
.warn { color: #dc2626; font-weight: 600; }
.pager {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 12px;
  font-size: 13px;
  color: #64748b;
}
.pager-btns { display: flex; gap: 8px; }
</style>
