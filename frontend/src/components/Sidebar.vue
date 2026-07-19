<script setup lang="ts">
import { computed } from 'vue'
import { useRouter, RouterLink } from 'vue-router'

defineProps<{
  collapsed: boolean
  alertCount: number
}>()

const emit = defineEmits<{ (e: 'toggle'): void }>()

const router = useRouter()

const role = computed(() => localStorage.getItem('role') || 'user')
const username = computed(() => localStorage.getItem('username') || 'user')

interface NavItem {
  path: string
  label: string
  sublabel: string
  adminOnly?: boolean
  icon: string
}

const navItems: NavItem[] = [
  {
    path: '/dashboard',
    label: '仪表盘',
    sublabel: 'DASHBOARD',
    icon: 'dashboard',
  },
  {
    path: '/agent',
    label: 'Agent 助手',
    sublabel: 'AGENT',
    icon: 'agent',
  },
  {
    path: '/history',
    label: '历史查询',
    sublabel: 'HISTORY',
    icon: 'history',
  },
  {
    path: '/reports',
    label: '报告生成',
    sublabel: 'REPORTS',
    icon: 'report',
  },
  {
    path: '/settings',
    label: '系统设置',
    sublabel: 'SETTINGS',
    icon: 'settings',
    adminOnly: true,
  },
]

function handleLogout() {
  localStorage.clear()
  router.push('/login')
}
</script>

<template>
  <aside
    class="flex flex-col h-full transition-all"
    style="flex-shrink: 0; transition-duration: 200ms;"
    :style="{ width: collapsed ? '56px' : '200px', background: '#080f1d', borderRight: '1px solid rgba(0,200,248,0.1)' }"
  >
    <!-- Logo -->
    <div
      class="flex items-center gap-3 px-3 py-4"
      style="border-bottom: 1px solid rgba(0,200,248,0.08); min-height: 56px;"
    >
      <div
        class="w-8 h-8 flex-shrink-0 flex items-center justify-center"
        style="border: 1px solid rgba(0,200,248,0.3); border-radius: 2px;"
      >
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
          <rect x="1" y="1" width="6" height="6" stroke="#00c8f8" stroke-width="1.2" />
          <rect x="9" y="1" width="6" height="6" stroke="#00f0aa" stroke-width="1.2" />
          <rect x="1" y="9" width="6" height="6" stroke="#00f0aa" stroke-width="1.2" />
          <rect x="9" y="9" width="6" height="6" stroke="#00c8f8" stroke-width="1.2" fill="rgba(0,200,248,0.15)" />
        </svg>
      </div>
      <div v-if="!collapsed" class="overflow-hidden">
        <div class="font-display font-700 text-sm tracking-wider" style="color: #00c8f8; letter-spacing: 0.12em;">
          EDGEVISION
        </div>
        <div class="text-xs" style="color: #334155; font-size: 9px; letter-spacing: 0.15em;">INDUSTRIAL AI</div>
      </div>
    </div>

    <!-- Nav -->
    <nav class="flex-1 py-3 flex flex-col gap-0.5 px-2 overflow-y-auto">
      <RouterLink
        v-for="item in navItems.filter((it) => !it.adminOnly || role === 'admin')"
        :key="item.path"
        :to="item.path"
        custom
        v-slot="{ isActive, navigate }"
      >
        <button
          @click="navigate"
          class="relative flex items-center gap-2.5 px-2 py-2 text-xs transition-all"
          :style="{
            background: isActive ? 'rgba(0,200,248,0.1)' : 'transparent',
            border: `1px solid ${isActive ? 'rgba(0,200,248,0.3)' : 'transparent'}`,
            borderRadius: '2px',
            color: isActive ? '#00c8f8' : '#64748b',
          }"
        >
          <span class="flex-shrink-0 w-4 h-4 flex items-center justify-center">
            <!-- dashboard -->
            <svg v-if="item.icon === 'dashboard'" width="16" height="16" viewBox="0 0 16 16" fill="none">
              <rect x="1" y="1" width="6" height="6" stroke="currentColor" stroke-width="1.2" />
              <rect x="9" y="1" width="6" height="6" stroke="currentColor" stroke-width="1.2" />
              <rect x="1" y="9" width="6" height="6" stroke="currentColor" stroke-width="1.2" />
              <rect x="9" y="9" width="6" height="6" stroke="currentColor" stroke-width="1.2" fill="currentColor" fill-opacity="0.15" />
            </svg>
            <!-- history -->
            <svg v-else-if="item.icon === 'history'" width="16" height="16" viewBox="0 0 16 16" fill="none">
              <circle cx="8" cy="8" r="6.5" stroke="currentColor" stroke-width="1.2" />
              <path d="M8 4.5V8L10.5 10" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" />
            </svg>
            <!-- agent -->
            <svg v-else-if="item.icon === 'agent'" width="16" height="16" viewBox="0 0 16 16" fill="none">
              <circle cx="8" cy="6" r="3" stroke="currentColor" stroke-width="1.2" />
              <path d="M3 14c0-2.8 2.2-5 5-5s5 2.2 5 5" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" />
              <circle cx="8" cy="6" r="0.6" fill="currentColor" />
            </svg>
            <!-- report -->
            <svg v-else-if="item.icon === 'report'" width="16" height="16" viewBox="0 0 16 16" fill="none">
              <rect x="2" y="1" width="10" height="13" rx="1" stroke="currentColor" stroke-width="1.2" />
              <path d="M5 5h6M5 8h6M5 11h4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" />
              <path d="M12 10l2 2-2 2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            <!-- settings -->
            <svg v-else width="16" height="16" viewBox="0 0 16 16" fill="none">
              <circle cx="8" cy="8" r="2.5" stroke="currentColor" stroke-width="1.2" />
              <path
                d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.2 3.2l1.4 1.4M11.4 11.4l1.4 1.4M3.2 12.8l1.4-1.4M11.4 4.6l1.4-1.4"
                stroke="currentColor" stroke-width="1.2" stroke-linecap="round"
              />
            </svg>
          </span>
          <div v-if="!collapsed" class="flex-1 text-left">
            <div class="font-500">{{ item.label }}</div>
            <div class="mono" style="font-size: 8px; opacity: 0.5; letter-spacing: 0.1em;">{{ item.sublabel }}</div>
          </div>
        </button>
      </RouterLink>
    </nav>

    <!-- 底部 -->
    <div style="border-top: 1px solid rgba(0,200,248,0.08)">
      <div class="px-3 py-3 flex items-center gap-2">
        <div
          class="w-7 h-7 flex-shrink-0 flex items-center justify-center text-xs font-700 uppercase"
          style="background: rgba(0,200,248,0.15); border: 1px solid rgba(0,200,248,0.3); border-radius: 2px; color: #00c8f8; font-family: 'Rajdhani', sans-serif;"
        >
          {{ username[0] }}
        </div>
        <div v-if="!collapsed" class="flex-1 min-w-0">
          <div class="text-xs font-500 truncate">{{ username }}</div>
          <div class="text-xs mono" style="font-size: 9px; color: #475569; text-transform: uppercase;">{{ role }}</div>
        </div>
        <div
          v-if="!collapsed && alertCount > 0"
          class="w-5 h-5 rounded-full flex items-center justify-center text-xs font-700"
          style="background: #ff3b5c; color: #fff; font-size: 9px;"
        >
          {{ alertCount }}
        </div>
      </div>

      <div class="flex gap-1 px-2 pb-3">
        <button
          @click="emit('toggle')"
          class="flex-1 py-1.5 text-xs transition-all"
          style="background: rgba(0,200,248,0.04); border: 1px solid rgba(0,200,248,0.12); border-radius: 2px; color: #475569;"
        >
          {{ collapsed ? '›' : '‹' }}
        </button>
        <button
          v-if="!collapsed"
          @click="handleLogout"
          class="flex-1 py-1.5 text-xs transition-all"
          style="background: rgba(255,59,92,0.05); border: 1px solid rgba(255,59,92,0.2); border-radius: 2px; color: #ff3b5c;"
        >
          退出
        </button>
      </div>
    </div>
  </aside>
</template>
