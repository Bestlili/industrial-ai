<script setup lang="ts">
// Day 5 实现：报告生成页
// 对应 plan.md Day 5：前端报告生成页，接入 POST /api/report/generate
// 边云协同架构 B：报告生成走云端 8081（LLM 可用时由 DeepSeek 生成，不可用时模板降级）
// 约束 §4.1：降级模式下报告由模板生成，仍可用
import { ref, computed, onMounted } from 'vue'
import { reportApi, type ReportResult } from '@/api'
import MarkdownIt from 'markdown-it'

const md = new MarkdownIt({
  html: false,
  linkify: true,
  typographer: true,
  breaks: true,
})

// --- 表单状态 ---
const period = ref<'daily' | 'weekly'>('daily')
const reportDate = ref<string>(new Date().toISOString().slice(0, 10))

// --- 生成状态 ---
const loading = ref(false)
const errorMsg = ref<string>('')
const report = ref<ReportResult | null>(null)
const generatedAt = ref<string>('')

// --- 历史报告列表（localStorage 持久化，便于答辩演示） ---
interface ReportRecord {
  period: 'daily' | 'weekly'
  date: string
  generated_at: string
  source: 'llm' | 'template'
  report_text: string
  report_path: string
}
const history = ref<ReportRecord[]>([])
const STORAGE_KEY = 'report_history'

function loadHistory() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (raw) history.value = JSON.parse(raw) as ReportRecord[]
  } catch { /* ignore */ }
}

function saveHistory() {
  try {
    // 只保留最近 20 条
    history.value = history.value.slice(0, 20)
    localStorage.setItem(STORAGE_KEY, JSON.stringify(history.value))
  } catch { /* ignore */ }
}

onMounted(loadHistory)

// --- 生成报告 ---
async function generate() {
  if (loading.value) return
  loading.value = true
  errorMsg.value = ''
  report.value = null
  try {
    const res = await reportApi.generate(period.value, reportDate.value)
    if (res.code !== 0 && res.code !== '0') {
      errorMsg.value = res.message || '生成失败'
    } else {
      report.value = res.data as ReportResult
      generatedAt.value = new Date().toLocaleString('zh-CN', { hour12: false })
      // 加入历史
      if (report.value) {
        history.value.unshift({
          period: period.value,
          date: reportDate.value,
          generated_at: generatedAt.value,
          source: report.value.source,
          report_text: report.value.report_text,
          report_path: report.value.report_path,
        })
        saveHistory()
      }
    }
  } catch (e: any) {
    errorMsg.value = `网络错误：${e?.message || e}`
  } finally {
    loading.value = false
  }
}

// --- 渲染 Markdown ---
const renderedHtml = computed(() => {
  if (!report.value?.report_text) return ''
  try {
    return md.render(report.value.report_text)
  } catch {
    return `<pre>${report.value.report_text}</pre>`
  }
})

// --- 查看/删除历史 ---
function viewHistory(rec: ReportRecord) {
  report.value = {
    report_text: rec.report_text,
    report_path: rec.report_path,
    source: rec.source,
    period: rec.period,
  }
  generatedAt.value = rec.generated_at
  period.value = rec.period
  reportDate.value = rec.date
}

function deleteHistory(idx: number) {
  history.value.splice(idx, 1)
  saveHistory()
}

function clearHistory() {
  if (!confirm('确定清空所有历史报告？')) return
  history.value = []
  saveHistory()
}

// --- 导出 ---
function exportMarkdown() {
  if (!report.value?.report_text) return
  const blob = new Blob([report.value.report_text], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `report_${period.value}_${reportDate.value}.md`
  a.click()
  URL.revokeObjectURL(url)
}

function exportHtml() {
  if (!renderedHtml.value) return
  const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><title>报告 ${reportDate.value}</title>
  <style>
    body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:800px;margin:40px auto;padding:0 20px;color:#1e293b;line-height:1.6}
    h1,h2,h3{color:#0f172a;border-bottom:1px solid #e2e8f0;padding-bottom:4px}
    code{background:#f1f5f9;padding:2px 6px;border-radius:3px;font-family:Consolas,monospace}
    table{border-collapse:collapse;width:100%}th,td{border:1px solid #cbd5e1;padding:6px 10px}
  </style></head><body>${renderedHtml.value}</body></html>`
  const blob = new Blob([html], { type: 'text/html;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `report_${period.value}_${reportDate.value}.html`
  a.click()
  URL.revokeObjectURL(url)
}

// --- 打印 ---
function printReport() {
  if (!renderedHtml.value) return
  const w = window.open('', '_blank')
  if (!w) return
  w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>报告</title>
  <style>
    body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:800px;margin:40px auto;padding:0 20px;color:#1e293b;line-height:1.6}
    h1,h2,h3{color:#0f172a;border-bottom:1px solid #e2e8f0;padding-bottom:4px}
    code{background:#f1f5f9;padding:2px 6px;border-radius:3px}
  </style></head><body>${renderedHtml.value}</body></html>`)
  w.document.close()
  w.focus()
  setTimeout(() => { w.print(); }, 300)
}

// --- 状态标签 ---
function sourceLabel(s: string) {
  return s === 'llm' ? { text: 'LLM 生成', color: '#00f0aa' } : { text: '模板降级', color: '#ffb020' }
}
</script>

<template>
  <div class="flex flex-col gap-4">
    <!-- 顶部：参数 + 生成按钮 -->
    <div class="panel p-4">
      <div class="text-xs mb-3 flex items-center justify-between" style="color: #64748b;">
        <span>报告生成 · REPORT GENERATION</span>
        <span class="mono" style="font-size: 9px; color: #475569;">云端 LLM · 不可用时模板降级 (§4.1)</span>
      </div>
      <div class="flex items-end gap-4">
        <div class="flex flex-col gap-1">
          <label class="text-xs" style="color: #64748b;">报告类型</label>
          <div class="flex gap-1">
            <button
              @click="period = 'daily'"
              class="px-3 py-1.5 text-xs transition-all"
              :style="{
                background: period === 'daily' ? 'rgba(0,200,248,0.15)' : 'transparent',
                border: `1px solid ${period === 'daily' ? 'rgba(0,200,248,0.4)' : 'rgba(100,116,139,0.2)'}`,
                color: period === 'daily' ? '#00c8f8' : '#64748b',
              }"
            >日报</button>
            <button
              @click="period = 'weekly'"
              class="px-3 py-1.5 text-xs transition-all"
              :style="{
                background: period === 'weekly' ? 'rgba(0,200,248,0.15)' : 'transparent',
                border: `1px solid ${period === 'weekly' ? 'rgba(0,200,248,0.4)' : 'rgba(100,116,139,0.2)'}`,
                color: period === 'weekly' ? '#00c8f8' : '#64748b',
              }"
            >周报</button>
          </div>
        </div>
        <div class="flex flex-col gap-1">
          <label class="text-xs" style="color: #64748b;">日期</label>
          <input
            v-model="reportDate"
            type="date"
            class="px-3 py-1.5 text-xs mono"
            style="background: #0e1a2e; border: 1px solid rgba(0,200,248,0.2); border-radius: 2px; color: #e2e8f0; outline: none;"
          />
        </div>
        <button
          @click="generate"
          :disabled="loading"
          class="px-4 py-1.5 text-xs font-500 transition-all"
          style="background: rgba(0,240,170,0.15); border: 1px solid rgba(0,240,170,0.4); border-radius: 2px; color: #00f0aa;"
        >
          <span v-if="loading" class="anim-pulse-dot inline-block w-1.5 h-1.5 rounded-full mr-1" style="background: #00f0aa;" />
          {{ loading ? '生成中...' : '生成报告' }}
        </button>
        <div class="ml-auto flex gap-2" v-if="report">
          <button @click="exportMarkdown" class="px-2 py-1.5 text-xs" style="background: rgba(0,200,248,0.05); border: 1px solid rgba(0,200,248,0.2); border-radius: 2px; color: #94a3b8;">导出 .md</button>
          <button @click="exportHtml" class="px-2 py-1.5 text-xs" style="background: rgba(0,200,248,0.05); border: 1px solid rgba(0,200,248,0.2); border-radius: 2px; color: #94a3b8;">导出 .html</button>
          <button @click="printReport" class="px-2 py-1.5 text-xs" style="background: rgba(0,200,248,0.05); border: 1px solid rgba(0,200,248,0.2); border-radius: 2px; color: #94a3b8;">打印</button>
        </div>
      </div>
      <div v-if="errorMsg" class="mt-3 text-xs px-3 py-2" style="background: rgba(255,59,92,0.08); border: 1px solid rgba(255,59,92,0.3); border-radius: 2px; color: #ff3b5c;">
        {{ errorMsg }}
      </div>
    </div>

    <!-- 主体：报告预览 + 历史列表 -->
    <div class="flex gap-4">
      <!-- 报告预览 -->
      <div class="panel p-4 flex-1" style="min-height: 400px;">
        <div class="text-xs mb-3 flex items-center justify-between" style="color: #64748b;">
          <span>报告预览 · PREVIEW</span>
          <div v-if="report" class="flex items-center gap-3 mono" style="font-size: 9px;">
            <span :style="{ color: sourceLabel(report.source).color }">{{ sourceLabel(report.source).text }}</span>
            <span style="color: #475569;">{{ generatedAt }}</span>
          </div>
        </div>
        <div v-if="!report" class="flex items-center justify-center" style="height: 360px;">
          <div class="text-xs mono" style="color: #475569;">
            选择类型与日期，点击「生成报告」<br/>
            <span style="font-size: 9px;">报告由云端 LLM 生成，断网时自动降级为模板</span>
          </div>
        </div>
        <div v-else class="markdown-body text-xs" style="color: #cbd5e1; line-height: 1.7; max-height: 600px; overflow-y: auto; padding-right: 8px;" v-html="renderedHtml"></div>
      </div>

      <!-- 历史报告列表 -->
      <div class="panel p-4" style="width: 280px;">
        <div class="text-xs mb-3 flex items-center justify-between" style="color: #64748b;">
          <span>历史报告 · HISTORY</span>
          <button v-if="history.length" @click="clearHistory" class="text-xs" style="color: #ff3b5c; font-size: 9px;">清空</button>
        </div>
        <div v-if="!history.length" class="text-xs mono" style="color: #475569; padding: 20px 0; text-align: center;">
          暂无历史报告
        </div>
        <div v-else class="flex flex-col gap-1.5" style="max-height: 540px; overflow-y: auto;">
          <div
            v-for="(rec, i) in history"
            :key="i"
            class="p-2 cursor-pointer transition-all"
            style="background: rgba(0,200,248,0.03); border: 1px solid rgba(0,200,248,0.1); border-radius: 2px;"
            @click="viewHistory(rec)"
          >
            <div class="flex items-center justify-between mb-1">
              <span class="text-xs font-500" style="color: #00c8f8;">{{ rec.period === 'daily' ? '日报' : '周报' }}</span>
              <span class="mono" style="font-size: 9px;" :style="{ color: sourceLabel(rec.source).color }">{{ sourceLabel(rec.source).text }}</span>
            </div>
            <div class="text-xs mono" style="font-size: 9px; color: #64748b;">{{ rec.date }}</div>
            <div class="text-xs mono" style="font-size: 9px; color: #475569;">{{ rec.generated_at }}</div>
            <div class="mt-1 flex justify-end">
              <button
                @click.stop="deleteHistory(i)"
                class="text-xs"
                style="color: #ff3b5c; font-size: 9px;"
              >删除</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.markdown-body :deep(h1) {
  font-size: 16px; color: #00c8f8; border-bottom: 1px solid rgba(0,200,248,0.2);
  padding-bottom: 4px; margin: 12px 0 8px;
}
.markdown-body :deep(h2) {
  font-size: 14px; color: #00f0aa; margin: 10px 0 6px;
}
.markdown-body :deep(h3) {
  font-size: 12px; color: #e2e8f0; margin: 8px 0 4px;
}
.markdown-body :deep(p) { margin: 4px 0; }
.markdown-body :deep(ul), .markdown-body :deep(ol) { padding-left: 20px; margin: 4px 0; }
.markdown-body :deep(li) { margin: 2px 0; }
.markdown-body :deep(code) {
  background: rgba(0,200,248,0.1); padding: 1px 4px; border-radius: 2px;
  font-family: 'Consolas', monospace; font-size: 11px; color: #00c8f8;
}
.markdown-body :deep(table) { border-collapse: collapse; width: 100%; margin: 6px 0; }
.markdown-body :deep(th), .markdown-body :deep(td) {
  border: 1px solid rgba(100,116,139,0.3); padding: 4px 8px; font-size: 11px;
}
.markdown-body :deep(hr) { border: none; border-top: 1px solid rgba(100,116,139,0.2); margin: 10px 0; }
.markdown-body :deep(blockquote) {
  border-left: 3px solid rgba(0,200,248,0.3); padding-left: 10px; color: #94a3b8; margin: 6px 0;
}
</style>
