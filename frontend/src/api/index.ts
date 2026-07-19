/**
 * REST API 调用封装（约束 §11.2：API 调用统一放 src/api/，禁止组件内直接 fetch）
 * 对应《API文档》：统一响应 {code,message,data}，JWT Bearer 头
 */

const BASE = '/api'

export interface ApiResponse<T = unknown> {
  code: string
  message: string
  data: T | null
}

function authHeaders(): Record<string, string> {
  const token = localStorage.getItem('token') || ''
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function request<T>(path: string, options: RequestInit = {}): Promise<ApiResponse<T>> {
  const res = await fetch(`${BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders(),
      ...(options.headers || {}),
    },
  })
  // 401 → 清 token 跳登录
  if (res.status === 401) {
    localStorage.removeItem('token')
    localStorage.removeItem('role')
    localStorage.removeItem('username')
    if (location.pathname !== '/login') location.assign('/login')
  }
  return res.json() as Promise<ApiResponse<T>>
}

// --- 认证（API文档 §2.1）---
export const authApi = {
  login: (username: string, password: string) =>
    request<{ token: string; expires_at: string; role: string; username: string }>('/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
}

// --- 检测历史（§2.2）---
export const detectionApi = {
  history: (params: {
    start: string
    end: string
    type?: string
    status?: string
    limit?: number
    offset?: number
  }) => {
    const q = new URLSearchParams(params as Record<string, string>).toString()
    return request(`/detection/history?${q}`)
  },
}

// --- 传感器历史（§2.3）---
export const sensorApi = {
  history: (params: { start: string; end: string; fields?: string; interval?: string }) => {
    const q = new URLSearchParams(params as Record<string, string>).toString()
    return request(`/sensor/history?${q}`)
  },
}

// --- Agent 聊天（§2.4）---
export const agentApi = {
  chat: (session_id: string | null, message: string) =>
    request<{ session_id: string; degraded: boolean; accepted: boolean }>('/agent/chat', {
      method: 'POST',
      body: JSON.stringify({ session_id, message }),
    }),
}

// --- 报告生成（§2.5）---
export const reportApi = {
  generate: (period: 'daily' | 'weekly', date?: string) =>
    request<{ report_id: string; report_text: string; report_path: string; generated_at: string }>(
      '/report/generate',
      { method: 'POST', body: JSON.stringify({ period, date }) },
    ),
}

// --- 控制（admin，§2.6 控制 API）---
export const controlApi = {
  fan: (state: 'on' | 'off') =>
    request<{ ok: boolean; actual_state: string; source: string }>('/control/fan', {
      method: 'POST',
      body: JSON.stringify({ state }),
    }),
}

// --- 阈值配置（admin）---
export const configApi = {
  getThreshold: () => request('/config/threshold'),
  setThreshold: (payload: Record<string, number>) =>
    request('/config/threshold', { method: 'POST', body: JSON.stringify(payload) }),
}
