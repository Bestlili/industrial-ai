/**
 * REST API 调用封装（约束 §11.2：API 调用统一放 src/api/，禁止组件内直接 fetch）
 * 对应《API文档》：统一响应 {code,message,data}，JWT Bearer 头
 *
 * 边云协同架构 B：
 *   - edgeApi  → 边缘端 (Jetson)  : 检测/传感器/状态/控制
 *   - cloudApi → 云端 (电脑)      : Agent 问答/报告/认证/历史
 * 通过 VITE_EDGE_HOST / VITE_CLOUD_HOST 环境变量配置；未配置时回退到 vite 代理 /api
 */

// ---------------------------------------------------------------------------
// 基址解析：优先环境变量，回退到同源 /api（vite 代理）
// ---------------------------------------------------------------------------

const EDGE_HOST = (import.meta.env.VITE_EDGE_HOST as string | undefined) || ''
const CLOUD_HOST = (import.meta.env.VITE_CLOUD_HOST as string | undefined) || ''

function edgeBase(): string {
  return EDGE_HOST ? `${EDGE_HOST}/api` : '/api'
}
function cloudBase(): string {
  return CLOUD_HOST ? `${CLOUD_HOST}/api` : '/api'
}

export interface ApiResponse<T = unknown> {
  code: string | number
  message: string
  data: T | null
}

function authHeaders(): Record<string, string> {
  const token = localStorage.getItem('token') || ''
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function request<T>(
  base: string,
  path: string,
  options: RequestInit = {},
): Promise<ApiResponse<T>> {
  const res = await fetch(`${base}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders(),
      ...(options.headers || {}),
    },
  })
  if (res.status === 401) {
    localStorage.removeItem('token')
    localStorage.removeItem('role')
    localStorage.removeItem('username')
    if (location.pathname !== '/login') location.assign('/login')
  }
  return res.json() as Promise<ApiResponse<T>>
}

// 便捷别名
const edgeReq = <T>(path: string, opts: RequestInit = {}) => request<T>(edgeBase(), path, opts)
const cloudReq = <T>(path: string, opts: RequestInit = {}) => request<T>(cloudBase(), path, opts)

// ---------------------------------------------------------------------------
// 认证（云端，§2.1）
// ---------------------------------------------------------------------------
export const authApi = {
  login: (username: string, password: string) =>
    cloudReq<{ token: string; expires_at: string; role: string; username: string }>('/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
}

// ---------------------------------------------------------------------------
// 检测（边缘端，§2.2）
// ---------------------------------------------------------------------------
export const detectionApi = {
  history: (params: {
    start: string
    end: string
    type?: string
    status?: string
    page?: number
    page_size?: number
  }) => {
    const q = new URLSearchParams(
      Object.entries(params)
        .filter(([, v]) => v !== undefined && v !== '')
        .reduce((acc, [k, v]) => { acc[k] = String(v); return acc }, {} as Record<string, string>)
    ).toString()
    return edgeReq<{
      total: number
      page: number
      page_size: number
      items: Array<{
        id: number
        timestamp: string
        image_id: string
        type: string
        confidence: number | null
        status: string
        image_path: string | null
        date: string
      }>
    }>(`/detection/history?${q}`)
  },
  latest: () => edgeReq('/detection/latest'),
  summary: (window: string = 'last_1h') =>
    edgeReq(`/detection/summary?window=${encodeURIComponent(window)}`),
}

// ---------------------------------------------------------------------------
// 传感器（边缘端，§2.3）
// ---------------------------------------------------------------------------
export const sensorApi = {
  history: (params: { start: string; end: string; page?: number; page_size?: number }) => {
    const q = new URLSearchParams(
      Object.entries(params)
        .filter(([, v]) => v !== undefined && v !== '')
        .reduce((acc, [k, v]) => { acc[k] = String(v); return acc }, {} as Record<string, string>)
    ).toString()
    return edgeReq<{
      total: number
      page: number
      page_size: number
      items: Array<{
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
      }>
    }>(`/sensor/history?${q}`)
  },
  latest: () => edgeReq('/sensor/latest'),
}

// ---------------------------------------------------------------------------
// 健康评分（边缘端，Day3）
// ---------------------------------------------------------------------------
export const healthApi = {
  latest: () => edgeReq('/health/latest'),
}

// ---------------------------------------------------------------------------
// Agent 聊天（云端，§2.4）
// ---------------------------------------------------------------------------
export const agentApi = {
  chat: (session_id: string | null, message: string) =>
    cloudReq<{
      session_id: string
      final_reply: string
      degraded: boolean
      llm_available: boolean
      tools_called: string[]
      actions: string[]
      duration_ms: number
    }>('/agent/chat', {
      method: 'POST',
      body: JSON.stringify({ session_id, query: message }),
    }),
  traces: (limit: number = 20) => cloudReq(`/agent/traces?limit=${limit}`),
}

// ---------------------------------------------------------------------------
// 报告生成（云端，§2.5）
// ---------------------------------------------------------------------------
export interface ReportResult {
  report_text: string
  report_path: string
  source: 'llm' | 'template'
  period: string
}
export const reportApi = {
  generate: (period: 'daily' | 'weekly', date?: string) =>
    cloudReq<ReportResult>(
      '/report/generate',
      { method: 'POST', body: JSON.stringify({ period, date }) },
    ),
}

// ---------------------------------------------------------------------------
// 控制（边缘端，admin，§2.6）
// ---------------------------------------------------------------------------
export const controlApi = {
  fan: (action: 'on' | 'off', source: 'agent' | 'user' = 'user') =>
    edgeReq<{ ok: boolean; actual_state: string; source: string; retries: number }>(
      '/control/fan',
      { method: 'POST', body: JSON.stringify({ action, source }) },
    ),
  fanState: () => edgeReq<{ state: string; source: string; updated_at: number; retries: number; last_error: string }>(
    '/control/fan/state',
  ),
  ruleEngineStatus: () => edgeReq<{ running: boolean; tick_count: number; last_cpu_t: number; rules: Record<string, number> }>(
    '/rule_engine/status',
  ),
}

// ---------------------------------------------------------------------------
// 阈值配置（admin）
// ---------------------------------------------------------------------------
export const configApi = {
  getThreshold: () => edgeReq('/config/threshold'),
  setThreshold: (payload: Record<string, number>) =>
    edgeReq('/config/threshold', { method: 'POST', body: JSON.stringify(payload) }),
}

// ---------------------------------------------------------------------------
// 边缘端状态（供前端 Dashboard 显示连接状态）
// ---------------------------------------------------------------------------
export const edgeApi = {
  status: () => edgeReq('/status'),
  health: () => edgeReq('/health'),
}
