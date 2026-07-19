/**
 * WebSocket 组合式函数（约束 §11.2：WebSocket 连接放 src/composables/）
 * 对应《技术规范说明书》§2.2 WebSocket 事件：detection/sensor/health/agent_reply/alarm
 * 约束 §9：前端 detection 节流 2fps（每 500ms 取最新帧）
 *
 * 后端事件格式（见 backend/websocket/ws_manager.py）：
 *   { type: 'detection'|'sensor'|'health'|'agent_reply'|'alarm',
 *     timestamp: string, data: {...} }
 */

import { ref, onUnmounted } from 'vue'

// ---------------------------------------------------------------------------
// 事件类型定义（与后端 ws_manager.py 对齐）
// ---------------------------------------------------------------------------

export interface DetectionBox {
  x1: number; y1: number; x2: number; y2: number
  confidence: number
  cls_id: number
  cls_name: string
}

export interface DetectionData {
  image_id: string
  status: 'pass' | 'fail' | 'low_conf'
  max_confidence: number
  inference_ms: number
  model_backend: string
  fail_boxes: DetectionBox[]
  low_conf_boxes: DetectionBox[]
  /** JPEG base64 预览帧（已画检测框） */
  frame?: string | null
}

export interface SensorData {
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
  valid: boolean
  invalid_reason: string
}

export interface HealthData {
  timestamp: string
  score: number
  level: 'normal' | 'attention' | 'risk'
  temp_penalty?: number
  runtime_penalty?: number
  defect_penalty?: number
  trend?: 'up' | 'down' | 'stable'
}

export interface AgentReplyData {
  timestamp: string
  session_id?: string
  reply?: string
  actions?: string[]
  degraded?: boolean
  [k: string]: unknown
}

export interface AlarmData {
  timestamp: string
  code?: string
  message: string
  level?: string
  [k: string]: unknown
}

export interface WsEvent {
  type: 'detection' | 'sensor' | 'health' | 'agent_reply' | 'alarm'
  timestamp: string
  data: DetectionData | SensorData | HealthData | AgentReplyData | AlarmData
}

// ---------------------------------------------------------------------------
// 组合式函数
// ---------------------------------------------------------------------------

export interface UseWebSocketOptions {
  /** detection 事件节流间隔（ms），默认 500（约束 §9: 2fps） */
  detectionThrottleMs?: number
  /** 自动重连间隔（ms），默认 3000 */
  reconnectIntervalMs?: number
  /** 是否自动连接，默认 true */
  autoConnect?: boolean
}

export function useWebSocket(opts: UseWebSocketOptions = {}) {
  const detectionThrottleMs = opts.detectionThrottleMs ?? 500
  const reconnectIntervalMs = opts.reconnectIntervalMs ?? 3000
  const autoConnect = opts.autoConnect ?? true

  const connected = ref(false)
  const degraded = ref(false)
  const latestDetection = ref<WsEvent | null>(null)
  const latestSensor = ref<WsEvent | null>(null)
  const latestHealth = ref<WsEvent | null>(null)
  const agentReplies = ref<WsEvent[]>([])
  const alarms = ref<WsEvent[]>([])

  let ws: WebSocket | null = null
  let lastDetectionEmitTs = 0
  let pendingDetection: WsEvent | null = null
  let pendingDetectionTimer: number | null = null
  let reconnectTimer: number | null = null
  let manualClose = false

  function connect() {
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
      return
    }
    manualClose = false
    // 边云协同架构 B：WS 直连边缘端 (Jetson)
    // 优先读 VITE_EDGE_HOST 环境变量；未配置时回退到 vite 代理 /ws
    const edgeHost = import.meta.env.VITE_EDGE_HOST as string | undefined
    if (edgeHost) {
      const proto = edgeHost.startsWith('https') ? 'wss'
        : edgeHost.startsWith('http') ? 'ws'
        : (location.protocol === 'https:' ? 'wss' : 'ws')
      // 把 http(s)://host:port 转成 ws(s)://host:port
      const wsBase = edgeHost.replace(/^https:/, 'wss:').replace(/^http:/, 'ws:')
      // 若 edgeHost 已是 ws/wss 前缀则直接用
      const url = edgeHost.startsWith('ws') ? `${edgeHost}/ws` : `${wsBase}/ws`
      ws = new WebSocket(url)
    } else {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      ws = new WebSocket(`${proto}://${location.host}/ws`)
    }

    ws.onopen = () => {
      connected.value = true
      if (reconnectTimer) {
        clearTimeout(reconnectTimer)
        reconnectTimer = null
      }
    }

    ws.onclose = () => {
      connected.value = false
      if (!manualClose) scheduleReconnect()
    }

    ws.onerror = () => {
      connected.value = false
    }

    ws.onmessage = (ev) => {
      let msg: WsEvent
      try {
        msg = JSON.parse(ev.data as string) as WsEvent
      } catch {
        return
      }
      dispatch(msg)
    }
  }

  function dispatch(msg: WsEvent) {
    switch (msg.type) {
      case 'detection': {
        // 节流：仅当距上次 emit > throttle 才更新；否则保留最新待发
        const now = Date.now()
        if (now - lastDetectionEmitTs >= detectionThrottleMs) {
          latestDetection.value = msg
          lastDetectionEmitTs = now
          pendingDetection = null
          if (pendingDetectionTimer) {
            clearTimeout(pendingDetectionTimer)
            pendingDetectionTimer = null
          }
        } else {
          pendingDetection = msg
          // 确保节流窗口结束后一定会渲染最新帧（避免漏帧）
          if (!pendingDetectionTimer) {
            const wait = detectionThrottleMs - (now - lastDetectionEmitTs)
            pendingDetectionTimer = window.setTimeout(() => {
              pendingDetectionTimer = null
              if (pendingDetection) {
                latestDetection.value = pendingDetection
                lastDetectionEmitTs = Date.now()
                pendingDetection = null
              }
            }, Math.max(wait, 30))
          }
        }
        break
      }
      case 'sensor':
        latestSensor.value = msg
        break
      case 'health':
        latestHealth.value = msg
        break
      case 'agent_reply':
        agentReplies.value = [...agentReplies.value.slice(-50), msg]
        if ((msg.data as AgentReplyData).degraded) degraded.value = true
        break
      case 'alarm':
        alarms.value = [...alarms.value.slice(-19), msg]
        break
    }
  }

  function scheduleReconnect() {
    if (reconnectTimer || manualClose) return
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null
      connect()
    }, reconnectIntervalMs)
  }

  function send(payload: unknown) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload))
    }
  }

  function close() {
    manualClose = true
    if (reconnectTimer) {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
    if (pendingDetectionTimer) {
      clearTimeout(pendingDetectionTimer)
      pendingDetectionTimer = null
    }
    if (ws) {
      ws.onclose = null
      ws.close()
      ws = null
    }
    connected.value = false
  }

  if (autoConnect) {
    // 延迟到浏览器环境（避免 SSR 报错）
    if (typeof window !== 'undefined') {
      connect()
    }
  }

  onUnmounted(close)

  return {
    connected,
    degraded,
    latestDetection,
    latestSensor,
    latestHealth,
    agentReplies,
    alarms,
    connect,
    send,
    close,
  }
}
