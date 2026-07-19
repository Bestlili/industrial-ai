/**
 * WebSocket 组合式函数（约束 §11.2：WebSocket 连接放 src/composables/）
 * 对应《技术规范说明书》§2.2 WebSocket 事件：detection/sensor/health/agent_reply/alarm
 * 约束 §9：前端 detection 节流 2fps（每 500ms 取最新帧）
 */

import { ref, onUnmounted, type Ref } from 'vue'

export type WsEvent =
  | { event: 'detection'; image_id: string; timestamp: string; defects: Array<{ type: string; count: number; conf: number }>; summary: { total: number; pass: number; fail: number; low_conf: number }; annotated_frame?: string }
  | { event: 'sensor'; timestamp: string; data: Record<string, number> }
  | { event: 'health'; timestamp: string; score: number; level: string; trend: string; suggestion: string }
  | { event: 'agent_reply'; session_id: string; reply: string; actions: string[]; degraded: boolean }
  | { event: 'alarm'; level: string; message: string; timestamp: string }

export interface UseWebSocketOptions {
  /** detection 事件节流间隔（ms），默认 500（约束 §9: 2fps） */
  detectionThrottleMs?: number
}

export function useWebSocket(opts: UseWebSocketOptions = {}) {
  const detectionThrottleMs = opts.detectionThrottleMs ?? 500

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
  let reconnectTimer: number | null = null

  function connect() {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    ws = new WebSocket(`${proto}://${location.host}/ws`)

    ws.onopen = () => {
      connected.value = true
      if (reconnectTimer) {
        clearTimeout(reconnectTimer)
        reconnectTimer = null
      }
    }

    ws.onclose = () => {
      connected.value = false
      scheduleReconnect()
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
    switch (msg.event) {
      case 'detection': {
        // 节流：仅当距上次 emit > throttle 才更新；否则保留最新待发
        const now = Date.now()
        if (now - lastDetectionEmitTs >= detectionThrottleMs) {
          latestDetection.value = msg
          lastDetectionEmitTs = now
          pendingDetection = null
        } else {
          pendingDetection = msg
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
        agentReplies.value = [...agentReplies.value, msg]
        if (msg.degraded) degraded.value = true
        break
      case 'alarm':
        alarms.value = [...alarms.value.slice(-9), msg]
        break
    }
  }

  function scheduleReconnect() {
    if (reconnectTimer) return
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null
      connect()
    }, 3000)
  }

  function send(payload: unknown) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload))
    }
  }

  function close() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
    if (ws) {
      ws.onclose = null
      ws.close()
      ws = null
    }
    connected.value = false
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
